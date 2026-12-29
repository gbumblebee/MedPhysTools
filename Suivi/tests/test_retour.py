"""Vérifie le retour au contrôle : rapports proposés, et lancement du Notebook."""

import sys
import time

import pytest
from conftest import importer
from medphystools.interface.application import lire_arguments

from medphyssuivi.retour import NotebookLance, commande_notebook, rapports_du_point
from medphyssuivi.series import lire_series


def point(cahier, position=0):
    return lire_series(cahier).series["lin.a"].points[position]


def joindre_pdf(cahier, page, dossier, nom):
    source = dossier / nom
    source.write_bytes(b"%PDF-1.4 " + nom.encode())
    piece = cahier.joindre_fichier(page, source)
    lue = cahier.lire_page(page)
    pieces = [*lue.pieces_jointes, piece]
    cahier.modifier_page(lue.model_copy(update={"pieces_jointes": pieces}), "PDF joint")


def test_le_rapport_de_l_analyse_passe_avant_les_pdf_de_la_page(
    cahier, controler, tmp_path
):
    page = controler(0)
    joindre_pdf(cahier, page, tmp_path, "constructeur.pdf")
    rapport = point(cahier).dossier / "rapport"
    (rapport / "figures").mkdir(parents=True)
    (rapport / "figures" / "graphe.pdf").write_bytes(b"%PDF")
    assert [f.name for f in rapports_du_point(cahier, point(cahier)).fichiers] == [
        "constructeur.pdf"
    ]
    (rapport / "linearite.pdf").write_bytes(b"%PDF")
    assert rapports_du_point(cahier, point(cahier)).fichiers == (
        rapport / "linearite.pdf",
    )


def test_plusieurs_pdf_joints_sont_tous_proposes(cahier, controler, tmp_path):
    page = controler(0)
    for nom in ("a.pdf", "b.PDF"):
        joindre_pdf(cahier, page, tmp_path, nom)
    assert len(rapports_du_point(cahier, point(cahier)).fichiers) == 2


def test_l_absence_de_rapport_a_une_raison(cahier, controler, tmp_path):
    page = controler(0)
    assert "aucun PDF" in rapports_du_point(cahier, point(cahier)).raison

    joindre_pdf(cahier, page, tmp_path, "a.pdf")
    (fichier,) = rapports_du_point(cahier, point(cahier)).fichiers
    fichier.unlink()
    assert "introuvable" in rapports_du_point(cahier, point(cahier)).raison

    importer(cahier, tmp_path, "01/02/2025;lin.a;10;0,1;MBq;\n")
    ancien = point(cahier)
    assert ancien.historique
    assert "historique" in rapports_du_point(cahier, ancien).raison


def test_une_page_disparue_est_expliquee(cahier, controler):
    page = controler(0)
    ancien = point(cahier)
    cahier.supprimer_page(page)
    assert "illisible" in rapports_du_point(cahier, ancien).raison


def test_la_commande_est_comprise_par_le_notebook(cahier, controler):
    page = controler(0)
    commande = commande_notebook(cahier, page)
    lus = lire_arguments(commande[3:])
    assert lus.page == page
    assert (cahier.racine / "archive.toml").samefile(f"{lus.archive}/archive.toml")


@pytest.mark.parametrize(
    ("code", "attendu"),
    [("raise SystemExit('module absent')", "module absent"), ("pass", "")],
)
def test_un_lancement_rate_est_explique(code, attendu):
    lance = NotebookLance([sys.executable, "-c", code])
    lance.processus.wait(timeout=30)
    erreur = lance.erreur()
    assert attendu in erreur
    assert bool(erreur) is bool(attendu)


def test_un_notebook_ouvert_n_est_pas_une_erreur():
    lance = NotebookLance([sys.executable, "-c", "import time; time.sleep(30)"])
    time.sleep(0.2)
    assert lance.erreur() == ""
    lance.processus.kill()
    lance.processus.wait(timeout=30)
