"""Validate released mechanical files. Optionally compare a fresh CAD build."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import cadquery as cq
import ezdxf
from ezdxf import bbox
import numpy as np
from pypdf import PdfReader
import trimesh

ROOT = Path(__file__).resolve().parent.parent
REF = json.loads((ROOT / "source/validation.json").read_text(encoding="utf-8"))
EXP = ROOT / "source/exports"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def near(actual, expected, label, tolerance=0.002):
    check(np.allclose(actual, expected, rtol=0, atol=tolerance),
          f"{label} — measured {actual}, expected {expected}")


def check_layers(model, name):
    """Check XY contour closure halfway through each nominal 0.2 mm print layer."""
    heights = np.arange(0.1, model.bounds[1, 2], 0.2)
    for z in heights:
        lines = trimesh.intersections.mesh_plane(model, [0, 0, 1], [0, 0, z])
        # Snap floating-point noise before counting the two edges meeting at each endpoint.
        points = np.rint(lines[:, :, :2] * 1_000_000).astype(np.int64)
        points = points[np.any(points[:, 0] != points[:, 1], axis=1)]
        _, degree = np.unique(points.reshape(-1, 2), axis=0, return_counts=True)
        check(len(degree) > 0 and np.all(degree == 2), f"{name} invalid section at Z={z:.2f} mm")
    return len(heights)


def meshes(compare):
    paths = sorted((ROOT / "print").rglob("*.stl"))
    check({p.stem for p in paths} == set(REF["parts"]) and len(paths) == 6, "STL inventory")
    for p in paths:
        ref = REF["parts"][p.stem]
        model = trimesh.load_mesh(p)
        check(model.is_watertight and model.is_volume and model.is_winding_consistent, p.name)
        check(len(model.split(only_watertight=False)) == 1, p.name + " disconnected shell")
        near(model.extents, ref["print_dimensions_mm"], p.name)
        near(model.volume / 1000, ref["volume_cm3"], p.name, 0.005)
        near(model.bounds[0], [0, 0, 0], "Print bed " + p.name)
        if compare:
            built = trimesh.load_mesh(EXP / p.name)
            check(built.is_volume, "Invalid regenerated mesh " + p.name)
            near(built.bounds, model.bounds, p.name)
            near(built.volume, model.volume, p.name, 0.05)
        layers = check_layers(model, p.name)
        print(p.name, len(model.faces), "faces, one watertight volume", model.extents.round(3),
              layers, "closed sections")


def step_models(compare):
    dims = {
        "01_monolithic_DDU_shell": [198.96, 118.28, 34.40],
        "02_base_mount_DDPro": [88.90, 82.291, 6.00],
        "03_U_diffuser_reference": [196.16, 115.48, 1.00],
        "assembly": REF["installed_extents_mm"],
    }
    for name, expected in dims.items():
        file = name + ".step"
        part = cq.importers.importStep(str(ROOT / "cad/step" / file)).val()
        check(part.isValid(), file)
        solids = part.Solids()
        check(len(solids) == (3 if name == "assembly" else 1), file + " solids")
        near([getattr(part.BoundingBox(), k + 'len') for k in "xyz"], expected, file)
        if name in REF["parts"]:
            near(part.Volume()/1000, REF["parts"][name]["volume_cm3"], file)
        if name == "assembly":
            for i, solid in enumerate(solids):
                for other in solids[:i]:
                    check(solid.intersect(other).Volume() < 0.001, "Assembly overlap")
        if compare:
            fresh = cq.importers.importStep(str(EXP / file)).val()
            check(fresh.isValid() and len(fresh.Solids()) == len(solids), "STEP solids " + file)
            near(part.Volume(), fresh.Volume(), file)
            near(part.Area(), fresh.Area(), file)
            # Test actual geometry, not a serializer's face order, IDs or timestamps.
            for a, b in zip(sorted(solids, key=lambda x: x.Volume()),
                            sorted(fresh.Solids(), key=lambda x: x.Volume())):
                near(a.Center().toTuple(), b.Center().toTuple(), file)
                for lhs, rhs in [(a, b), (b, a)]:
                    check(abs(lhs.cut(rhs).Volume()) < 0.001, file + " solid differs")
        print(file, len(solids), "solid(s)", expected)


def cut_profile(ms):
    # The cutter needs one simple, flat loop. Validate connectivity as well
    # as degree so two disconnected loops cannot pass the test.
    check(Counter(e.dxftype() for e in ms) == {"LINE": 8, "ARC": 6}, "Cut entities")
    near(sorted(e.dxf.radius for e in ms.query("ARC")), [1.6, 1.6, 2.4, 2.4, 9.6, 9.6], "Arc radii")
    near(list(bbox.extents(ms).size), [196.16, 115.48, 0], "Diffuser")
    graph = defaultdict(list)
    for obj in ms:
        endpoints = ((obj.dxf.start, obj.dxf.end) if obj.dxftype() == "LINE"
                     else (obj.start_point, obj.end_point))
        for point in endpoints:
            check(abs(point.z) < 1e-5, "DXF off Z=0")
        a, b = [tuple(round(v, 5) for v in pt[:2]) for pt in map(tuple, endpoints)]
        check(a != b, "Zero-length cut edge")
        graph[a].append(b)
        graph[b].append(a)
    pending, walked = [next(iter(graph))], set()
    while pending:
        pt = pending.pop()
        if pt in walked:
            continue
        walked.add(pt)
        check(len(set(graph[pt])) == 2, "Cut profile has gap/branch")
        pending.extend(graph[pt])
    check(len(walked) == len(graph), "Disconnected contour")


def drawings(compare):
    sheets = list((ROOT / "drawings/a3").glob("*.dxf"))
    check(len(sheets) == 3, "A3 inventory")
    cut = ROOT / "cad/cut/03_U_diffuser_outline_1mm.dxf"
    for path in [*sheets, cut] + ([EXP / cut.name] if compare else []):
        doc = ezdxf.readfile(path)
        report = doc.audit()
        check(doc.units == 4 and not report.errors, "DXF audit " + path.name)
        if path.name == cut.name:
            cut_profile(doc.modelspace())
    book = PdfReader(ROOT / "print/Pitwall-DDU-3D-Print-v0.29.pdf")
    check(len(book.pages) == len(book.outline) == 11, "Booklet page count/outline")
    check(str(book.root_object["/ViewerPreferences"]["/PrintScaling"]) == "/None", "Print scaling")
    a4 = ["hole-edge-dimensions-current", "fit-glass-and-holes-100-percent",
          "fit-glass-outline-100-percent", "fit-templates-100-percent", "dimension-overview"]
    originals = [ROOT / "drawings/a4" / (name + ".pdf") for name in a4]
    originals += [p.with_suffix(".pdf") for p in sorted(sheets)]
    for n, page in enumerate(book.pages):
        mm = [float(x)*25.4/72 for x in [page.mediabox.width, page.mediabox.height]]
        near(sorted(mm), [210,297] if n < 8 else [297,420], "Page " + str(n+1), 0.01)
        if n >= 3:
            source = PdfReader(originals[n-3])
            check(len(source.pages) == 1 and
                  source.pages[0].get_contents().get_data() == page.get_contents().get_data(),
                  "Booklet content changed " + str(n+1))
        if 3 <= n < 7:
            # Cairo stores these vectors in PDF points. Compare the actual line
            # segment, not the printed text "100 mm".
            start, span = None, False
            for values, op in page.get_contents().operations:
                if op in (b'm', b'l'):
                    point = tuple(map(float, values[:2]))
                    if op == b'l' and start and abs(start[1]-point[1]) < .01:
                        span |= math.isclose(abs(point[0]-start[0])*25.4/72, 100, abs_tol=.01)
                    start = point
            check(span, "Missing 100 mm reference on page " + str(n+1))
    print("A4 x 5, A3 x 3, 4 calibration lines, 11-page booklet, 4 DXFs OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", help="Compare source/exports with release files")
    args = parser.parse_args()
    if args.rebuild:
        report = json.loads((EXP / 'build-report.json').read_text(encoding='utf-8'))
        check(report['revision'] == REF['revision'], "Wrong model revision")
        check(report['parameters'] == json.loads((EXP.parent / "parameters.json").read_text(encoding="utf-8")),
              "Regenerate the CAD after editing parameters")
    params = ROOT / "source/parameters.json"
    check(hashlib.sha256(params.read_bytes()).hexdigest() == REF["parameters_sha256"], "Parameter snapshot")
    meshes(args.rebuild)
    step_models(args.rebuild)
    drawings(args.rebuild)
    print("Digital geometry checks passed. Physical fit and load capacity are unverified.")
