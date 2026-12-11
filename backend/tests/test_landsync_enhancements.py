"""Unit and API contract tests for LandSync reconciliation, generator, matching, and quality scoring."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
import openpyxl
from shapely.geometry import Polygon

from app.main import app
from app.models.entities import FindingSeverity
from app.services.matching import MatchingConfig, ParcelInput, match_parcels, normalize_plot_id
from app.services.quality_scoring import (
    compute_after_harmonization_metrics,
    compute_before_harmonization_metrics,
)
from app.services.synthetic_generator import generate_synthetic_dataset

client = TestClient(app)


def test_synthetic_generator_all_departments_and_formats() -> None:
    for dept in ("revenue", "survey", "planning", "legacy"):
        ds = generate_synthetic_dataset(
            department=dept,
            record_count=10,
            export_format="geojson",
            error_percentage=30.0,
            seed=101,
        )
        assert ds.record_count == 10
        assert ds.filename == f"synthetic_{dept}_parcels.geojson"
        parsed = json.loads(ds.content.decode("utf-8"))
        assert parsed["type"] == "FeatureCollection"
        assert len(parsed["features"]) == 10

    # Verify CSV, Excel, JSON, Shapefile exports
    csv_ds = generate_synthetic_dataset(department="revenue", record_count=6, export_format="csv", seed=7)
    assert b"khasra_no" in csv_ds.content

    xlsx_ds = generate_synthetic_dataset(department="survey", record_count=6, export_format="excel", seed=7)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_ds.content))
    assert wb.active.max_row == 7  # header + 6 rows

    json_ds = generate_synthetic_dataset(department="planning", record_count=6, export_format="json", seed=7)
    assert len(json.loads(json_ds.content.decode("utf-8"))) == 6

    shp_ds = generate_synthetic_dataset(department="legacy", record_count=6, export_format="shapefile", seed=7)
    with zipfile.ZipFile(io.BytesIO(shp_ds.content)) as zf:
        names = zf.namelist()
        assert any(name.endswith(".shp") for name in names)
        assert any(name.endswith(".dbf") for name in names)
        assert any(name.endswith(".prj") for name in names)


def test_matching_engine_exact_conflict_duplicate_and_unmatched() -> None:
    assert normalize_plot_id("SYN-0001") == "SYN1"
    assert normalize_plot_id("syn 01") == "SYN1"

    poly_a = Polygon([(77.200, 28.610), (77.202, 28.610), (77.202, 28.612), (77.200, 28.612), (77.200, 28.610)])
    poly_b = Polygon([(77.2001, 28.6101), (77.2021, 28.6101), (77.2021, 28.6121), (77.2001, 28.6121), (77.2001, 28.6101)])
    poly_far = Polygon([(77.240, 28.640), (77.242, 28.640), (77.242, 28.642), (77.240, 28.642), (77.240, 28.640)])

    file_rev = uuid4()
    file_srv = uuid4()

    rec_1 = ParcelInput(uuid4(), "SYN-0001", "Aarav Sharma", 1.50, "Agricultural", "REV-1", file_rev, poly_a)
    rec_2 = ParcelInput(uuid4(), "syn0001", "Aarav Sharma", 1.52, "Agricultural", "REV-1", file_srv, poly_b)
    rec_3 = ParcelInput(uuid4(), "SYN-0002", "Meera Patel", 2.00, "Residential", "REV-2", file_rev, poly_a)
    rec_4 = ParcelInput(uuid4(), "SYN-0002", "Rohan Verma", 3.20, "Commercial", "SRV-2", file_srv, poly_b)
    rec_5 = ParcelInput(uuid4(), "SYN-0999", "Unmatched Owner", 1.00, "Greenbelt", "LEG-99", file_rev, poly_far)

    summary = match_parcels([rec_1, rec_2, rec_3, rec_4, rec_5], MatchingConfig())
    assert rec_5.id in summary.unmatched_record_ids
    assert summary.conflict_count >= 1

    pair_12 = next(
        c for c in summary.candidates if {c.record_a_id, c.record_b_id} == {rec_1.id, rec_2.id}
    )
    assert pair_12.match_classification if hasattr(pair_12, "match_classification") else pair_12.classification == "exact_match"
    assert pair_12.confidence_score >= 0.85

    pair_34 = next(
        c for c in summary.candidates if {c.record_a_id, c.record_b_id} == {rec_3.id, rec_4.id}
    )
    assert pair_34.classification == "conflict_match"
    assert pair_34.field_differences["owner_name"]["conflict"] is True
    assert pair_34.field_differences["area_acres"]["conflict"] is True
    assert pair_34.field_differences["land_use"]["conflict"] is True


def test_quality_scoring_before_and_after() -> None:
    fid = uuid4()
    files = {fid: SimpleNamespace(id=fid, metadata_json={"source_crs": "EPSG:4326"})}
    raw_rows = [
        SimpleNamespace(
            uploaded_file_id=fid,
            parse_error=None,
            original_data={
                "khasra_no": "SYN-001",
                "recorded_holder": "Aarav Sharma",
                "area_acres": 1.5,
                "registration_date": "2024-01-10",
                "declared_crs": "EPSG:4326",
                "geometry": {"type": "Polygon", "coordinates": [[[77.2, 28.6], [77.201, 28.6], [77.201, 28.601], [77.2, 28.601], [77.2, 28.6]]]},
            },
        ),
        SimpleNamespace(
            uploaded_file_id=fid,
            parse_error=None,
            original_data={"khasra_no": "SYN-002", "recorded_holder": "", "area_acres": -5},
        ),
    ]
    before = compute_before_harmonization_metrics(raw_rows, files)
    assert 0 <= before.overall_score <= 100
    assert before.geometry_validity == 50.0

    rec_id_1, rec_id_2 = uuid4(), uuid4()
    harm_rows = [
        SimpleNamespace(id=rec_id_1, plot_id="SYN-001", owner_name="Aarav Sharma", area_acres=Decimal("1.5"), recorded_at=date(2024, 1, 10), geometry="geom", source_crs="EPSG:4326"),
        SimpleNamespace(id=rec_id_2, plot_id="SYN-002", owner_name=None, area_acres=None, recorded_at=None, geometry=None, source_crs=None),
    ]
    findings = [
        SimpleNamespace(harmonized_record_id=rec_id_2, code="qa_owner_present", severity=FindingSeverity.WARNING),
        SimpleNamespace(harmonized_record_id=rec_id_2, code="qa_area_positive", severity=FindingSeverity.CRITICAL),
    ]
    after = compute_after_harmonization_metrics(harm_rows, findings, [], valid_geometry_ids={rec_id_1})
    assert after.geometry_validity == 50.0
    assert after.attribute_consistency == 50.0
    assert after.overall_score > 0


def test_new_endpoints_require_authentication() -> None:
    assert client.post("/api/v1/generator/preview", json={}).status_code == 401
    assert client.get(f"/api/v1/reconciliation/jobs/{uuid4()}").status_code == 401
    assert client.post("/api/v1/simulator/run", json={"job_ids": [str(uuid4())]}).status_code == 401
    assert client.get(f"/api/v1/quality/jobs/{uuid4()}/metrics").status_code == 401
    assert client.get("/api/v1/map/overlaps").status_code == 401
    assert client.get(f"/api/v1/reports/jobs/{uuid4()}/excel").status_code == 401
