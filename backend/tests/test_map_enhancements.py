"""Integration tests for Parcel Map multi-source layers, PostGIS overlaps, CRS, and intelligence."""

from __future__ import annotations

import json
from uuid import uuid4

from fastapi.testclient import TestClient
from pyproj import Transformer
from shapely.geometry import Polygon, mapping
from shapely.ops import transform as shapely_transform
from sqlalchemy import delete, select

from app.database.session import SessionLocal
from app.main import app
from app.models.entities import AuditLog, User, Workspace, WorkspaceMembership

client = TestClient(app)


def test_map_overlaps_exclude_boundary_touches_and_intelligence_consistent() -> None:
    email = f"map-test-{uuid4().hex[:10]}@example.com"
    password = "correct-horse-battery-staple"
    user_id = None

    try:
        reg = client.post("/api/v1/auth/register", json={"email": email, "password": password})
        assert reg.status_code == 201
        token = reg.json()["access_token"]
        user_id = reg.json()["user"]["id"]
        headers = {"Authorization": f"Bearer {token}"}

        # 1. Revenue parcel A (0.000..0.002) and adjacent touching parcel C (0.002..0.004) - shared boundary ONLY!
        # 2. Survey parcel B (0.001..0.003) - 50% overlap with A and 50% overlap with C!
        # 3. Planning parcel D in EPSG:32643 (same plot_id as A, testing duplicate ID across sources + CRS transform)
        poly_a = Polygon([(77.200, 28.610), (77.202, 28.610), (77.202, 28.612), (77.200, 28.612), (77.200, 28.610)])
        poly_c = Polygon([(77.202, 28.610), (77.204, 28.610), (77.204, 28.612), (77.202, 28.612), (77.202, 28.610)])
        poly_b = Polygon([(77.201, 28.610), (77.203, 28.610), (77.203, 28.612), (77.201, 28.612), (77.201, 28.610)])

        to_utm = Transformer.from_crs("EPSG:4326", "EPSG:32643", always_xy=True).transform
        poly_d_utm = shapely_transform(to_utm, poly_a)

        rev_fc = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "geometry": mapping(poly_a), "properties": {"khasra_no": "SYN-100", "recorded_holder": "Aarav Sharma", "area_acres": 10.0}},
                {"type": "Feature", "geometry": mapping(poly_c), "properties": {"khasra_no": "SYN-102", "recorded_holder": "Meera Patel", "area_acres": 10.0}},
            ],
        }
        srv_fc = {
            "type": "FeatureCollection",
            "features": [
                {"type": "Feature", "geometry": mapping(poly_b), "properties": {"survey_id": "SYN-101", "proprietor_name": "Rohan Verma", "area_acres": 10.0}},
            ],
        }
        pln_fc = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "EPSG:32643"}},
            "features": [
                {"type": "Feature", "geometry": mapping(poly_d_utm), "properties": {"parcel_id": "syn100", "landholder": "Aarav S.", "area_acres": 12.5}},
            ],
        }

        upload = client.post(
            "/api/v1/ingestion/uploads",
            headers=headers,
            data={"source_name": "Map Overlap Test"},
            files=[
                ("files", ("revenue_test.geojson", json.dumps(rev_fc).encode(), "application/geo+json")),
                ("files", ("survey_test.geojson", json.dumps(srv_fc).encode(), "application/geo+json")),
                ("files", ("planning_test.geojson", json.dumps(pln_fc).encode(), "application/geo+json")),
            ],
        )
        assert upload.status_code == 201, upload.text
        job_id = upload.json()["job_id"]

        schema = client.get(f"/api/v1/harmonization/jobs/{job_id}/schema", headers=headers).json()
        decisions = [
            {"uploaded_file_id": f["uploaded_file_id"], "source_column": c["source_column"], "canonical_field": c["canonical_field"] or c["suggested_field"]}
            for f in schema["files"] for c in f["columns"]
        ]
        assert client.put(f"/api/v1/harmonization/jobs/{job_id}/mapping-decisions", headers=headers, json={"decisions": decisions}).status_code == 200
        wf = client.post(f"/api/v1/workflows/jobs/{job_id}/run", headers=headers)
        assert wf.status_code == 200, wf.text

        # Check map/parcels
        parcels_res = client.get(f"/api/v1/map/parcels?job_id={job_id}", headers=headers)
        assert parcels_res.status_code == 200
        parcels = parcels_res.json()
        assert parcels["count"] == 4
        depts = {f["properties"]["department"] for f in parcels["features"]}
        assert depts == {"revenue", "survey", "planning"}

        # Check department filter
        rev_only = client.get(f"/api/v1/map/parcels?job_id={job_id}&department=revenue", headers=headers).json()
        assert rev_only["count"] == 2

        # Check PostGIS overlaps: A<->C (boundary touch only) MUST be excluded!
        # B<->A and B<->C have real ~50% area overlaps; D has same plot_id as A so A<->D is excluded as duplicate plot_id,
        # while B<->D overlaps too. Verify A<->C is NOT in overlaps!
        ov_res = client.get(f"/api/v1/map/overlaps?job_id={job_id}", headers=headers)
        assert ov_res.status_code == 200
        # Also verify /api/v1/map/overlaps without job_id (default MapPage call)
        assert client.get("/api/v1/map/overlaps", headers=headers).status_code == 200
        overlaps = ov_res.json()
        pair_plots = {tuple(sorted((f["properties"]["first_plot"] or "", f["properties"]["second_plot"] or ""))) for f in overlaps["features"]}
        assert ("SYN-100", "SYN-102") not in pair_plots  # shared boundary excluded!
        assert ("SYN-100", "SYN-101") in pair_plots      # true 50% overlap included!
        ab_feat = next(f for f in overlaps["features"] if tuple(sorted((f["properties"]["first_plot"], f["properties"]["second_plot"]))) == ("SYN-100", "SYN-101"))
        assert ab_feat["properties"]["overlap_sqm"] > 1000
        assert 40.0 <= ab_feat["properties"]["overlap_pct_a"] <= 60.0
        assert ab_feat["properties"]["centroid_distance_m"] is not None

        # Check Parcel Intelligence for Planning parcel D (CRS transformed + duplicate ID match to A)
        parcel_d = next(f for f in parcels["features"] if f["properties"]["department"] == "planning")
        intel_res = client.get(f"/api/v1/map/parcels/{parcel_d['id']}/intelligence", headers=headers)
        assert intel_res.status_code == 200, intel_res.text
        intel = intel_res.json()
        assert intel["record"]["normalized_plot_id"] == "SYN100"
        assert intel["record"]["source_crs"] == "EPSG:32643"
        assert intel["record"]["geometry_valid"] is True
        assert intel["matching_candidates"]
        assert intel["transformation_history"]
        assert isinstance(intel["audit_events"], list) and len(intel["audit_events"]) > 0
        assert "SYNTHETIC DEMO PARCELS" in intel["synthetic_notice"]

        # Verify Begusarai default coordinates in generator
        from app.services.synthetic_generator import generate_synthetic_dataset
        bg_ds = generate_synthetic_dataset(department="revenue", record_count=3, export_format="geojson", seed=1)
        bg_fc = json.loads(bg_ds.content.decode("utf-8"))
        lon0, lat0 = bg_fc["features"][0]["geometry"]["coordinates"][0][0]
        assert 25.3 < lat0 < 25.6 and 86.0 < lon0 < 86.3
        assert bg_fc["features"][0]["properties"]["district_code"] == "Begusarai"

        # Submit conflict decision from map intelligence and verify audit trail
        cand_id = intel["matching_candidates"][0]["candidate_id"]
        dec = client.post(
            f"/api/v1/reconciliation/candidates/{cand_id}/decision",
            headers=headers,
            json={"decision": "correction_requested", "notes": "Verified via map test"},
        )
        assert dec.status_code == 200
        assert dec.json()["review_status"] == "correction_requested"
    finally:
        if user_id:
            with SessionLocal.begin() as db:
                workspace_ids = db.scalars(
                    select(WorkspaceMembership.workspace_id).where(WorkspaceMembership.user_id == user_id)
                ).all()
                db.execute(delete(AuditLog).where(AuditLog.workspace_id.in_(workspace_ids)))
                db.execute(delete(Workspace).where(Workspace.id.in_(workspace_ids)))
                db.execute(delete(User).where(User.id == user_id))
