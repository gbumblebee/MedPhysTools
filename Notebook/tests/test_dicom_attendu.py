"""Séries DICOM attendues : une page copiée ou tirée d'un gabarit garde leurs emplacements."""

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from medphystools.duplication import page_dupliquee
from medphystools.gabarit import (
    DicomPrevu,
    creer_gabarit,
    depuis_toml,
    onglet_depuis_gabarit,
    onglets_choisissables,
    vers_toml,
)
from medphystools.page import (
    Copie,
    DicomAttendu,
    DicomImporte,
    Fichier,
    Identifiant,
    MesuresDicom,
    OngletDicom,
    Page,
    depuis_json,
    vers_json,
)

HEURE = datetime(2026, 11, 14, 9, 30, tzinfo=timezone(timedelta(hours=1)))


def serie(nom: str, modalite: str, commentaire: str = "") -> Fichier:
    return Fichier(
        nom=nom,
        stockage=Copie(empreinte="0" * 64, nom_origine=f"{nom}.zip"),
        commentaire=commentaire,
        dicom=DicomImporte(
            mode="fantome",
            modalite=modalite,
            study_instance_uid="1.2.3",
            series_instance_uid=f"1.2.3.{len(nom)}",
            frame_of_reference_uid="1.2.9",
            fichiers=120,
        ),
    )


@pytest.fixture
def page() -> Page:
    """Un CQ scanner : deux séries, des mesures tracées, et une valeur."""
    return Page(
        id="2026-11-14_cq-scanner_0001",
        titre="CQ scanner",
        date_mesure=HEURE,
        date_saisie=HEURE,
        auteur="G.",
        mesures=(
            serie("ct_catphan", "CT", "Catphan, 120 kV"),
            serie("ct_eau", "CT"),
            Identifiant(nom="kv", valeur="120"),
        ),
        onglets=(
            OngletDicom(
                id="o1",
                type="dicom",
                titre="Images",
                grandeurs=("ct_catphan", "ct_eau"),
                mesures=(MesuresDicom(cadre_reference="1.2.9"),),
            ),
        ),
    )


def dicom_de(page: Page) -> OngletDicom:
    return next(o for o in page.onglets if isinstance(o, OngletDicom))


def test_sans_les_valeurs_chaque_serie_devient_un_emplacement(page):
    copie = page_dupliquee(page, "2026-12-03_cq-scanner_0002", "CQ", HEURE, "G.", False)
    onglet = dicom_de(copie)
    assert onglet.grandeurs == ()
    assert onglet.mesures == ()
    assert onglet.attendus == (
        DicomAttendu(nom="ct_catphan", modalite="CT", commentaire="Catphan, 120 kV"),
        DicomAttendu(nom="ct_eau", modalite="CT"),
    )
    assert not any(isinstance(g, Fichier) for g in copie.mesures)


def test_les_emplacements_survivent_a_une_seconde_copie_vide(page):
    copie = page_dupliquee(page, "2026-12-03_cq-scanner_0002", "CQ", HEURE, "G.", False)
    encore = page_dupliquee(
        copie, "2026-12-04_cq-scanner_0003", "CQ", HEURE, "G.", False
    )
    assert dicom_de(encore).attendus == dicom_de(copie).attendus


def test_la_copie_complete_garde_les_series(page):
    copie = page_dupliquee(page, "2026-12-03_cq-scanner_0002", "CQ", HEURE, "G.", True)
    assert dicom_de(copie).grandeurs == ("ct_catphan", "ct_eau")
    assert dicom_de(copie).attendus == ()


def test_une_page_avec_des_emplacements_se_relit(page):
    copie = page_dupliquee(page, "2026-12-03_cq-scanner_0002", "CQ", HEURE, "G.", False)
    assert depuis_json(vers_json(copie)) == copie


def test_un_emplacement_ne_peut_pas_doubler_une_serie():
    with pytest.raises(ValidationError, match="ct_eau"):
        OngletDicom(
            id="o1",
            type="dicom",
            grandeurs=("ct_eau",),
            attendus=(DicomAttendu(nom="ct_eau"),),
        )
    with pytest.raises(ValidationError, match="ct_eau"):
        OngletDicom(
            id="o1",
            type="dicom",
            attendus=(DicomAttendu(nom="ct_eau"), DicomAttendu(nom="ct_eau")),
        )


def test_le_gabarit_propose_l_onglet_dicom_et_garde_ses_series(page):
    assert [o.type for o in onglets_choisissables(page)] == ["dicom"]
    gabarit = creer_gabarit(page, "cq-scanner", ["kv"], onglets=["o1"])
    (prevu,) = gabarit.onglets
    assert isinstance(prevu, DicomPrevu)
    assert prevu.titre == "Images"
    assert [a.nom for a in prevu.attendus] == ["ct_catphan", "ct_eau"]
    texte = vers_toml(gabarit)
    assert "1.2.3" not in texte  # Aucun UID, aucun fichier.
    assert "Catphan, 120 kV" in texte
    assert depuis_toml(texte) == gabarit


def test_une_page_tiree_du_gabarit_attend_ses_series(page):
    gabarit = creer_gabarit(page, "cq-scanner", ["kv"], onglets=["o1"])
    onglet = onglet_depuis_gabarit(gabarit.onglets[0], "o7")
    assert isinstance(onglet, OngletDicom)
    assert onglet.grandeurs == ()
    assert [a.nom for a in onglet.attendus] == ["ct_catphan", "ct_eau"]


def test_un_onglet_dicom_vide_n_est_pas_propose(page):
    vide = page.model_copy(
        update={"onglets": (OngletDicom(id="o1", type="dicom", titre="Images"),)}
    )
    assert onglets_choisissables(vide) == []
