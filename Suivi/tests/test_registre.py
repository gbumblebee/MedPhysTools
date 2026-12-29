"""Vérifie le registre des machines : lecture, entrées fausses, cahiers, modifications."""

import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from creer_demo import ACCELERATEUR, ACTIVIMETRE, SCANNER
from medphystools import Archive

from medphyssuivi.registre import (
    Machine,
    RegistreIllisible,
    RegistreRefuse,
    ajouter_machine,
    cahier_relatif,
    creer_registre,
    examiner_cahier,
    lire_registre,
    modifier_machine,
    retirer_machine,
)

A_LA_MAIN = """\
# Registre tenu par le service.
version = 1
site = "CHU X"

[[machine]]
nom = "Activimètre 1"   # celui du laboratoire chaud
service = "MN"
cahier = "archives/a1"

[[machine]]
nom = "Sans cahier"
service = "MN"

[[machine]]
nom = "Scanner 1"
service = "Radiologie"
cahier = "archives/s1"
"""


@pytest.fixture
def ecrit(tmp_path):
    """Écrit un registre à la main et renvoie son chemin."""

    def ecrire(texte, encodage="utf-8"):
        chemin = tmp_path / "machines.toml"
        chemin.write_text(texte, encoding=encodage)
        return chemin

    return ecrire


def raisons(registre):
    return {r.position: r.raison for r in registre.refusees}


# --- Lecture ----------------------------------------------------------------------------


def test_un_registre_est_relu_a_l_identique(demo):
    registre = lire_registre(demo)

    assert registre.site == "CHU de démonstration"
    assert registre.machines == (ACTIVIMETRE, SCANNER, ACCELERATEUR)
    assert registre.refusees == ()


def test_une_entree_fausse_n_empeche_pas_les_autres(ecrit):
    registre = lire_registre(ecrit(A_LA_MAIN))

    assert [m.nom for m in registre.machines] == ["Activimètre 1", "Scanner 1"]
    (refusee,) = registre.refusees
    assert (refusee.position, refusee.nom) == (2, "Sans cahier")
    assert refusee.raison == "« cahier » manque"


@pytest.mark.parametrize(
    ("champs", "attendu"),
    [
        ('service = "S"\ncahier = "c"', "« nom » manque"),
        ('nom = " "\nservice = "S"\ncahier = "c"', "« nom » est vide"),
        ('nom = "N"\nservice = 3\ncahier = "c"', "« service » doit être un texte"),
        ('nom = "N"\nservice = "S"\ncahier = "c"\nidentifant = "x"', "est inconnu"),
        ('nom = "N"\nservice = "S"\ncahier = "c"\nidentifiant = "x"', "numero-serie"),
        ('nom = "ACTIVIMÈTRE 1"\nservice = "S"\ncahier = "c"', "ce nom est déjà"),
        ('nom = "N"\nservice = "S"\ncahier = "./archives/a1"', "« Activimètre 1 »"),
    ],
)
def test_chaque_erreur_est_expliquee(ecrit, champs, attendu):
    registre = lire_registre(ecrit(f"{A_LA_MAIN}\n[[machine]]\n{champs}\n"))

    assert len(registre.machines) == 2
    assert attendu in raisons(registre)[4]


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ('site = "X"', "version = 1"),
        ("version = 2", "mettre à jour"),
        ("version = true", "version = 1"),
        ("version = ", "mal écrit"),
        ('version = 1\n[machine]\nnom = "N"', "deux crochets"),
        ('version = 1\n[[machine]]\ncahier = "\\\\s\\partage"', "apostrophes"),
    ],
)
def test_un_registre_inutilisable_est_explique(ecrit, texte, attendu):
    with pytest.raises(RegistreIllisible, match=attendu):
        lire_registre(ecrit(texte))


def test_un_registre_absent_ou_mal_encode_est_explique(tmp_path, ecrit):
    with pytest.raises(RegistreIllisible, match="introuvable"):
        lire_registre(tmp_path / "absent.toml")
    with pytest.raises(RegistreIllisible, match="UTF-8"):
        lire_registre(ecrit(A_LA_MAIN, "cp1252"))


def test_un_fichier_du_bloc_notes_est_lu(ecrit):
    assert len(lire_registre(ecrit(A_LA_MAIN, "utf-8-sig")).machines) == 2


# --- Cahiers ----------------------------------------------------------------------------


def test_les_cahiers_suivent_le_registre_deplace(demo, tmp_path):
    deplace = tmp_path / "ailleurs"
    shutil.move(demo.parent, deplace)
    registre = lire_registre(deplace / demo.name)

    etat = examiner_cahier(registre, ACTIVIMETRE)

    assert etat.probleme == ""
    assert len(etat.archive.identifiants()) == 1


def test_un_cahier_absent_est_explique_sans_gener_les_autres(demo):
    registre = lire_registre(demo)
    etats = {m.nom: examiner_cahier(registre, m) for m in registre.machines}

    assert etats["Accélérateur 1"].archive is None
    assert "introuvable" in etats["Accélérateur 1"].probleme
    assert etats["Scanner 1"].archive is not None


def test_un_dossier_qui_n_est_pas_un_cahier_est_explique(demo):
    registre = lire_registre(demo)
    registre.chemin_cahier(ACCELERATEUR).mkdir()

    etat = examiner_cahier(registre, ACCELERATEUR)

    assert etat.archive is None
    assert "n'est pas une archive" in etat.probleme


def test_le_cahier_d_une_autre_machine_est_signale(demo):
    registre = lire_registre(demo)
    Archive.creer(registre.chemin_cahier(ACCELERATEUR), "X", "G.", date(2025, 1, 1))

    etat = examiner_cahier(registre, ACCELERATEUR)

    assert etat.archive is not None
    assert "autre cahier" in etat.probleme


# --- Modifications ----------------------------------------------------------------------


def test_modifier_garde_le_reste_du_fichier(ecrit):
    chemin = ecrit(A_LA_MAIN)
    scanner = lire_registre(chemin).machines[1]
    nouveau = Machine("Scanner 2", "Radiologie", "archives/s1")

    registre = modifier_machine(chemin, scanner, nouveau)

    assert registre.machines[1] == nouveau
    assert chemin.read_text(encoding="utf-8") == A_LA_MAIN.replace(
        "Scanner 1", "Scanner 2"
    )


def test_ajouter_puis_retirer_rend_le_fichier_d_origine(ecrit):
    chemin = ecrit(A_LA_MAIN)

    registre = ajouter_machine(chemin, ACCELERATEUR)
    assert registre.machines[-1] == ACCELERATEUR
    assert len(registre.refusees) == 1
    registre = retirer_machine(chemin, ACCELERATEUR)

    assert ACCELERATEUR not in registre.machines
    assert chemin.read_text(encoding="utf-8").strip() == A_LA_MAIN.strip()


def test_l_identifiant_s_ajoute_et_se_retire(demo):
    sans = Machine(SCANNER.nom, SCANNER.service, SCANNER.cahier)

    assert modifier_machine(demo, SCANNER, sans).machines[1] == sans
    assert modifier_machine(demo, sans, SCANNER).machines[1] == SCANNER


@pytest.mark.parametrize(
    ("machine", "attendu"),
    [
        (Machine("scanner 1", "S", "c"), "existe déjà"),
        (Machine("N", "S", "archives/scanner_1"), "un cahier par machine"),
        (Machine("", "S", "c"), "« nom » manque"),
        (Machine("N", "S", "c", "mauvais"), "numero-serie"),
    ],
)
def test_une_machine_fausse_n_est_pas_ecrite(demo, machine, attendu):
    avant = demo.read_bytes()

    with pytest.raises(RegistreRefuse, match=attendu):
        ajouter_machine(demo, machine)

    assert demo.read_bytes() == avant


def test_une_machine_changee_entre_temps_n_est_pas_ecrasee(demo):
    ailleurs = Machine(SCANNER.nom, "Urgences", SCANNER.cahier, SCANNER.identifiant)
    modifier_machine(demo, SCANNER, ailleurs)

    with pytest.raises(RegistreRefuse, match="entre-temps"):
        modifier_machine(demo, SCANNER, Machine("Autre", "S", "c"))
    with pytest.raises(RegistreRefuse, match="entre-temps"):
        retirer_machine(demo, SCANNER)


def test_creer_ne_remplace_pas_un_registre(demo):
    with pytest.raises(FileExistsError):
        creer_registre(demo, "Autre")
    assert len(lire_registre(demo).machines) == 3


def test_deux_programmes_ajoutent_sans_se_perdre(tmp_path):
    chemin = tmp_path / "machines.toml"
    creer_registre(chemin, "CHU X")
    code = (
        "import sys\n"
        "from medphyssuivi.registre import Machine, ajouter_machine\n"
        "for i in range(10):\n"
        "    nom = f'{sys.argv[2]}{i}'\n"
        "    ajouter_machine(sys.argv[1], Machine(nom, 'S', nom))\n"
    )
    programmes = [
        subprocess.Popen(
            [sys.executable, "-c", code, str(chemin), nom], stderr=subprocess.PIPE
        )
        for nom in "ab"
    ]

    assert [p.communicate(timeout=60)[1] for p in programmes] == [b"", b""]
    assert len(lire_registre(chemin).machines) == 20


def test_un_cahier_s_ecrit_en_relatif(tmp_path):
    registre = tmp_path / "suivi" / "machines.toml"

    assert cahier_relatif(registre, tmp_path / "suivi" / "archives" / "a") == (
        "archives/a"
    )
    assert cahier_relatif(registre, tmp_path / "b") == "../b"


@pytest.mark.skipif(sys.platform != "win32", reason="Lettres de disque de Windows.")
def test_un_cahier_d_un_autre_disque_reste_absolu():
    assert cahier_relatif("C:/suivi/machines.toml", "Z:/a") == "Z:/a"
    assert Path(cahier_relatif("C:/suivi/m.toml", "//srv/p/a")) == Path("//srv/p/a")
