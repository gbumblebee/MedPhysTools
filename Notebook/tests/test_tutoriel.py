"""Vérifie que le tutoriel de lecture tourne encore : il cite beaucoup de l'API publique."""

import json
import os
import subprocess
import sys
from pathlib import Path

DOSSIER = Path(__file__).parent.parent / "docs" / "tutoriel"
CAHIER = DOSSIER / "lire_une_archive.ipynb"


def test_le_tutoriel_s_execute_du_debut_a_la_fin():
    cellules = json.loads(CAHIER.read_text(encoding="utf-8"))["cells"]
    code = "\n\n".join(
        "".join(c["source"]) for c in cellules if c["cell_type"] == "code"
    )
    assert "creer_archive_demo" in code
    resultat = subprocess.run(
        [sys.executable, "-c", code],
        cwd=DOSSIER,
        env={
            **os.environ,
            "MPLBACKEND": "Agg",
            "PYTHONPATH": str(DOSSIER),
            "PYTHONIOENCODING": "utf-8",  # Windows : console en cp1252 sinon
        },
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert resultat.returncode == 0, resultat.stderr


def test_le_tutoriel_est_enregistre_avec_ses_resultats_et_sans_erreur():
    cellules = json.loads(CAHIER.read_text(encoding="utf-8"))["cells"]
    sorties = [
        sortie for c in cellules if c["cell_type"] == "code" for sortie in c["outputs"]
    ]
    assert sorties
    assert not [s for s in sorties if s["output_type"] == "error"]


def test_le_cahier_vitrine_montre_chaque_type_d_onglet_et_le_dicom_complet(tmp_path):
    sys.path.insert(0, str(DOSSIER))
    try:
        from cahier_vitrine import creer_cahier_vitrine
    finally:
        sys.path.remove(str(DOSSIER))
    from medphystools import Archive
    from medphystools.page import Ajustement, ColonneCalculee, GrandeurDerivee

    dossier, identifiant = creer_cahier_vitrine(tmp_path / "Visite")
    archive = Archive(dossier)
    page = archive.lire_page(identifiant)

    assert page.statut == "corrigée"
    assert {o.type for o in page.onglets} == {
        "notes",
        "scalaires",
        "tableau",
        "graphes",
        "ajustements",
        "calculs",
        "dicom",
        "fichiers",
    }
    modalites = sorted(
        g.dicom.modalite for g in page.mesures if getattr(g, "dicom", None)
    )
    assert modalites == ["CT", "RTDOSE", "RTSTRUCT"]
    reperes = {
        g.dicom.frame_of_reference_uid
        for g in page.mesures
        if getattr(g, "dicom", None)
    }
    assert len(reperes) == 1
    dicom = next(o for o in page.onglets if o.type == "dicom")
    assert (
        dicom.mesures[0].rois
        and dicom.mesures[0].profils
        and dicom.mesures[0].annotations
    )

    ajustements = {g.nom: g for g in page.mesures if isinstance(g, Ajustement)}
    t12 = next(p for p in ajustements["fit_source"].parametres if p.nom == "T12")
    assert abs(t12.valeur - 6.0) < 0.1
    assert 0.2 < ajustements["fit_profil"].chi2_reduit < 2.0
    assert any(isinstance(g, GrandeurDerivee) for g in page.mesures)
    assert any(isinstance(g, ColonneCalculee) for g in page.mesures)
    assert [e.nature for e in archive.historique(identifiant)][-2:] == [
        "validation",
        "correction",
    ]
    assert archive.gabarits() == ["visite@1"]
