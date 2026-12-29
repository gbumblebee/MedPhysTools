"""Vérifie que plusieurs logiciels, dans des processus séparés, partagent une archive."""

import os
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from medphystools import verrou
from medphystools.archive import Archive, PageModifieeAilleurs
from medphystools.edition import modifier_champs
from medphystools.page import ColonneIdentifiant, Page, Tableau
from medphystools.verrou import ArchiveOccupee

HEURE = datetime(2026, 11, 14, 9, 30, tzinfo=timezone(timedelta(hours=1)))
MACHINE = "chu.mn.activimetre.capintec-crc55.{}"

# Un second logiciel : il prend le verrou, le dit, puis attend une ligne sur son entrée.
TENIR = """
import sys
from medphystools import Archive
from medphystools.verrou import nommer_logiciel
nommer_logiciel("MedPhysAnalysis")
with Archive(sys.argv[1]).reserver_ecriture():
    print("pris", flush=True)
    sys.stdin.readline()
"""

ECRIRE = """
import sys
from datetime import datetime
from pathlib import Path
from medphystools import Archive
from medphystools.edition import modifier_champs
racine, dossier, partagee, nom, nombre = sys.argv[1:]
archive = Archive(racine)
for i in range(int(nombre)):
    archive.joindre_dossier(partagee, dossier, f"analyses/{nom}_{i}")
    page = archive.lire_page(f"2026-11-14_{nom}_0001")
    archive.modifier_page(modifier_champs(page, titre=f"{nom} {i}"))
"""

LIRE = """
import sys
from pathlib import Path
from medphystools import Archive
racine, partagee, fin = sys.argv[1:]
archive = Archive(racine)
lectures = 0
while not Path(fin).exists():
    archive.lire_page(partagee)
    archive.historique(partagee)
    archive.chercher_identifiants(texte="alpha")
    lectures += 1
print(lectures)
"""


def page_simple(identifiant, **champs):
    return Page(
        id=identifiant,
        titre="L",
        date_mesure=HEURE,
        date_saisie=HEURE,
        auteur="G.",
        **champs,
    )


@pytest.fixture
def arc(tmp_path):
    return Archive.creer(tmp_path / "archive", "CHU X", "G.", date(2026, 11, 1))


@pytest.fixture
def page(arc):
    arc.creer_page(page_simple("2026-11-14_commune_0001"))
    return arc.lire_page("2026-11-14_commune_0001")


@pytest.fixture
def analyse(tmp_path):
    dossier = tmp_path / "analyse"
    dossier.mkdir()
    (dossier / "resultats.json").write_text("{}", encoding="utf-8")
    return dossier


def lancer(programme, *arguments):
    return subprocess.Popen(
        [sys.executable, "-c", programme, *map(str, arguments)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=os.environ | {"PYTHONUTF8": "1"},
    )


@pytest.fixture
def autre_logiciel(arc):
    """Un autre processus, qui écrit dans l'archive tant qu'on ne l'arrête pas."""
    processus = lancer(TENIR, arc.racine)
    assert processus.stdout.readline().strip() == "pris"
    yield processus
    processus.kill()
    processus.communicate()


def test_une_ecriture_refusee_dit_qui_ecrit(arc, page, autre_logiciel, monkeypatch):
    monkeypatch.setattr(verrou, "DELAI_ATTENTE", 0.2)

    with pytest.raises(ArchiveOccupee) as refus:
        arc.modifier_page(modifier_champs(page, titre="Autre"))

    message = refus.value.args[0]
    assert "MedPhysAnalysis" in message
    assert "Rien n'a été enregistré" in message
    assert arc.lire_page(page.id) == page


def test_l_ecriture_attend_la_fin_de_l_autre(arc, page, autre_logiciel):
    minuteur = threading.Timer(
        0.5, lambda: autre_logiciel.communicate("fini\n", timeout=30)
    )
    minuteur.start()

    assert arc.modifier_page(modifier_champs(page, titre="Autre"))
    minuteur.join()


def test_un_logiciel_arrete_brutalement_ne_bloque_pas(arc, page, autre_logiciel):
    autre_logiciel.kill()
    autre_logiciel.wait(timeout=30)

    assert arc.modifier_page(modifier_champs(page, titre="Autre"))


def test_deux_archives_ouvertes_ici_partagent_le_verrou(arc, page):
    seconde = Archive(arc.racine)
    fini = threading.Event()

    def ecrire():
        seconde.modifier_page(modifier_champs(page, titre="Autre"))
        fini.set()

    with arc.reserver_ecriture():
        fil = threading.Thread(target=ecrire)
        fil.start()
        assert not fini.wait(0.3)
    fil.join(30)
    assert fini.is_set()


def test_le_verrou_ne_garde_ni_nom_ni_fichier_ouvert(arc, page):
    arc.modifier_page(modifier_champs(page, titre="Autre"))

    assert (arc.racine / "objets" / ".verrou_ecriture").read_bytes() == b""
    arc.racine.rename(arc.racine.with_name("deplacee"))


def test_sans_ecart_l_ouverture_ne_reserve_rien(arc, page, autre_logiciel, monkeypatch):
    monkeypatch.setattr(verrou, "DELAI_ATTENTE", 0.0)

    assert arc.enregistrer_modifications_externes() == []


def test_deux_logiciels_ecrivent_pendant_que_d_autres_lisent(
    arc, page, analyse, tmp_path
):
    noms, nombre = ("alpha", "beta"), 15
    for nom in noms:
        arc.creer_page(page_simple(f"2026-11-14_{nom}_0001"))
    fin = tmp_path / "fin"
    lecteurs = [lancer(LIRE, arc.racine, page.id, fin) for _ in range(2)]
    ecrivains = [
        lancer(ECRIRE, arc.racine, analyse, page.id, nom, nombre) for nom in noms
    ]

    erreurs = [processus.communicate(timeout=120)[1] for processus in ecrivains]
    fin.touch()
    lectures = [processus.communicate(timeout=60) for processus in lecteurs]

    assert erreurs == ["", ""]
    assert [erreur for _, erreur in lectures] == ["", ""]
    assert all(int(nombre_lu) > 0 for nombre_lu, _ in lectures)
    pieces = {p.chemin for p in arc.lire_page(page.id).pieces_jointes}
    assert pieces == {
        f"pieces_jointes/analyses/{nom}_{i}/resultats.json"
        for nom in noms
        for i in range(nombre)
    }
    for nom in noms:
        lue = arc.lire_page(f"2026-11-14_{nom}_0001")
        assert lue.titre == f"{nom} {nombre - 1}"
    assert arc.modifications_non_tracees() == []
    # La création de l'archive, celle des trois pages, puis deux écritures par tour.
    assert len(arc._depot.commits()) == 4 + 2 * 2 * nombre


def test_deux_logiciels_declarent_chacun_leur_machine(arc):
    seconde = Archive(arc.racine)
    arc.declarer_machine(MACHINE.format(1))
    seconde.declarer_machine(MACHINE.format(2))

    assert Archive(arc.racine).configuration.machines == (
        MACHINE.format(1),
        MACHINE.format(2),
    )
    # La première archive ouverte accepte la machine déclarée par l'autre.
    arc.creer_page(page_simple("2026-11-14_m_0001", machine=MACHINE.format(2)))


def test_une_piece_ajoutee_ailleurs_est_gardee(arc, page, analyse):
    etat = arc.etat_page(page.id)
    Archive(arc.racine).joindre_dossier(page.id, analyse, "analyses/a")

    arc.modifier_page(modifier_champs(page, titre="Autre"), depuis=etat)

    lue = arc.lire_page(page.id)
    assert lue.titre == "Autre"
    assert len(lue.pieces_jointes) == 1


def test_une_modification_faite_ailleurs_n_est_pas_effacee(arc, page):
    etat = arc.etat_page(page.id)
    Archive(arc.racine).modifier_page(modifier_champs(page, description="Ailleurs"))

    with pytest.raises(PageModifieeAilleurs, match="autre logiciel"):
        arc.modifier_page(modifier_champs(page, titre="Autre"), depuis=etat)
    with pytest.raises(PageModifieeAilleurs):
        arc.valider_page(page.id, depuis=etat)

    assert arc.lire_page(page.id).description == "Ailleurs"


def test_un_tableau_modifie_ailleurs_n_est_pas_efface(arc):
    tableau = Tableau(
        nom="t",
        fichier="brut/t.csv",
        colonnes=[ColonneIdentifiant(nom="x")],
    )
    page = page_simple("2026-11-14_t_0001", mesures=[tableau])
    arc.creer_page(page, tableaux={"t": {"x": ["a", "b"]}})
    etat = arc.etat_page(page.id)
    Archive(arc.racine).modifier_page(etat.page, tableaux={"t": {"x": ["a", "c"]}})

    with pytest.raises(PageModifieeAilleurs):
        arc.modifier_page(modifier_champs(etat.page, titre="Autre"), depuis=etat)


def test_le_verrou_se_reprend_vite(arc):
    debut = time.perf_counter()
    for _ in range(100):
        with arc.reserver_ecriture():
            pass
    assert time.perf_counter() - debut < 5
