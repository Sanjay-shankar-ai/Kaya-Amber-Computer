"""Transactional rollback removing ONLY the synthetic MAT-* vendor catalog expansion.

Deletes strictly records tagged with `synthetic_tag = 'SYNTHETIC_MAT_EXPANSION_V1'` in
foreign-key-safe order (`eco_vendor_catalog` -> `eco_materials` -> `eco_vendors`),
preserving all original `ECO-MAT-*`, `ECO-VND-001..024`, `SKU-001..240`, POs, and history.
"""
from __future__ import annotations

import json
from typing import Any

from scripts.seed_material_catalog_expansion import SYNTHETIC_TAG, build_expansion_bundle
from src.config import get_settings
from src.storage.db import StateStore


def rollback_seed() -> dict[str, Any]:
    cfg = get_settings()
    bundle = build_expansion_bundle()
    sku_ids = [s["sku_id"] for s in bundle["vendor_catalog"]]
    mat_ids = [m["material_id"] for m in bundle["materials"]]
    vnd_ids = [v["vendor_id"] for v in bundle["vendors"]]

    store = StateStore()
    with store.transaction() as conn:
        sku_ph = ", ".join(["?"] * len(sku_ids))
        mat_ph = ", ".join(["?"] * len(mat_ids))
        vnd_ph = ", ".join(["?"] * len(vnd_ids))

        before_c = int(conn.execute("SELECT COUNT(*) FROM eco_vendor_catalog").fetchone()["count"])
        before_m = int(conn.execute("SELECT COUNT(*) FROM eco_materials").fetchone()["count"])
        before_v = int(conn.execute("SELECT COUNT(*) FROM eco_vendors").fetchone()["count"])

        conn.execute(
            f"DELETE FROM eco_vendor_catalog WHERE synthetic_tag = ? AND sku_id IN ({sku_ph})",
            (SYNTHETIC_TAG, *sku_ids),
        )
        conn.execute(
            f"DELETE FROM eco_materials WHERE synthetic_tag = ? AND material_id IN ({mat_ph})",
            (SYNTHETIC_TAG, *mat_ids),
        )
        conn.execute(
            f"DELETE FROM eco_vendors WHERE synthetic_tag = ? AND vendor_id IN ({vnd_ph})",
            (SYNTHETIC_TAG, *vnd_ids),
        )

        after_c = int(conn.execute("SELECT COUNT(*) FROM eco_vendor_catalog").fetchone()["count"])
        after_m = int(conn.execute("SELECT COUNT(*) FROM eco_materials").fetchone()["count"])
        after_v = int(conn.execute("SELECT COUNT(*) FROM eco_vendors").fetchone()["count"])

    manifest_path = cfg.data_dir / "synthetic_catalog_expansion_manifest.json"
    if manifest_path.exists():
        manifest_path.unlink()

    return {
        "synthetic_tag": SYNTHETIC_TAG,
        "vendor_catalog_deleted": before_c - after_c,
        "materials_deleted": before_m - after_m,
        "vendors_deleted": before_v - after_v,
        "remaining": {"vendors": after_v, "materials": after_m, "vendor_catalog": after_c},
    }


if __name__ == "__main__":
    print(json.dumps(rollback_seed(), indent=2))
