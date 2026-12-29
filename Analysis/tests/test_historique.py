"""Les mesures antérieures au cahier rejoignent les analyses enregistrées dans un suivi."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from conftest import ids_par_tag
from medphystools.donnees_historiques import creer_page_historique, lire_historique

from medphysanalysis import executer
from medphysanalysis.archivage import (
    analyses_enregistrees,
    enregistrer_analyse,
    mesures_historiques,
)
from medphysanalysis.script import (
    AnalyseRelue,
    Grandeur,
    InfoPage,
    ResultatsPrecedents,
)

CSV = Path(__file__).parents[1] / "exemples" / "historique_activimetre.csv"
ENTETE = "date;grandeur;valeur;u;unite;commentaire\n"


def importer(archive, dossier, lignes, nom="h.csv"):
    chemin = dossier / nom
    chemin.write_text(ENTETE + lignes, "utf-8")
    return creer_page_historique(archive, lire_historique(chemin), "G.")


def test_un_nom_avec_script_ne_vaut_que_pour_ce_script(demo, tmp_path):
    archive, _, _ = demo
    importer(
        archive,
        tmp_path,
        "01/02/2025;linearite.ecart;1;0,1;%;\n01/03/2025;ecart;2;;%;\n",
    )
    assert [m.valeur for m in mesures_historiques(archive, "linearite")] == [1, 2]
    (autre,) = mesures_historiques(archive, "constance")
    assert (autre.grandeur, autre.valeur, autre.u) == ("ecart", 2.0, 0.0)
    recentes = mesures_historiques(archive, "linearite", date(2025, 2, 15))
    assert [m.valeur for m in recentes] == [2]


def test_le_suivi_mele_historique_et_analyses(demo, tmp_path):
    archive, scripts, cache = demo
    creer_page_historique(archive, lire_historique(CSV), "G.")
    pages = ids_par_tag(archive, "linearite")
    ex = executer(
        scripts / "activimetre_linearite.py", archive, pages[-1:], cache=cache
    )
    enregistrer_analyse(archive, ex, "G.", ex.resultats.controles, "démo")

    precedents = ResultatsPrecedents(
        analyses_enregistrees(archive, "activimetre_linearite"),
        mesures_historiques(archive, "activimetre_linearite"),
    )
    serie = precedents.serie("ecart_max")
    assert serie["origine"].tolist() == ["historique"] * 10 + ["analyse"]
    assert serie["valeur"].tolist()[:2] == [0.9, 0.6]
    assert serie["u"].tolist()[:2] == pytest.approx([0.4, 0.4])
    assert len(precedents) == 1  # une mesure historique n'est pas une analyse
    assert precedents.serie("inconnue").empty

    script = scripts / "activimetre_constance.py"
    suivi = executer(script, archive, pages, cache=cache)
    assert suivi.erreur is None, suivi.erreur
    graphe = suivi.resultats.graphes["linearite"]
    assert len(graphe.x.valeurs) == 11
    assert "+3σ" in [r.nom for r in graphe.reperes]
    assert any("historique:" in p for p in suivi.analyse["precedents"])
    assert executer(script, archive, pages, cache=cache).depuis_cache
    # Une nouvelle mesure ancienne relance le calcul.
    importer(archive, tmp_path, "01/12/2024;ecart_max;1,9;0,4;%;\n")
    relance = executer(script, archive, pages, cache=cache)
    assert not relance.depuis_cache
    assert len(relance.resultats.graphes["linearite"].x.valeurs) == 12


def test_l_unite_historique_est_convertie_dans_celle_des_analyses(demo, tmp_path):
    archive, scripts, cache = demo
    ex = executer(
        scripts / "activimetre_linearite.py",
        archive,
        ids_par_tag(archive, "linearite")[-1:],
        cache=cache,
    )
    enregistrer_analyse(archive, ex, "G.", ex.resultats.controles, "démo")
    analyses = analyses_enregistrees(archive, "activimetre_linearite")
    importer(archive, tmp_path, "01/02/2025;ecart_max;0,02;0,001;1;\n")
    serie = ResultatsPrecedents(
        analyses, mesures_historiques(archive, "activimetre_linearite")
    ).serie("ecart_max")
    assert set(serie["unite"]) == {"%"}
    assert serie["valeur"][0] == pytest.approx(2.0)
    assert serie["u"][0] == pytest.approx(0.1)
    importer(archive, tmp_path, "01/03/2025;ecart_max;5;;mm;\n", "mm.csv")
    with pytest.raises(ValueError):
        ResultatsPrecedents(
            analyses, mesures_historiques(archive, "activimetre_linearite")
        ).serie("ecart_max")


def test_un_script_qui_change_d_unite_garde_une_serie_coherente():
    debut = datetime(2026, 1, 1, tzinfo=timezone.utc)
    analyses = [
        AnalyseRelue(
            InfoPage(f"p{rang}", "", debut + timedelta(days=rang)),
            "s",
            version,
            debut,
            {"a": grandeur},
            {},
            Path(),
        )
        for rang, (version, grandeur) in enumerate(
            [("1", Grandeur(2.0, 0.1, "GBq")), ("2", Grandeur(1990.0, 50.0, "MBq"))]
        )
    ]
    serie = ResultatsPrecedents(analyses).serie("a")
    assert serie["valeur"].tolist() == pytest.approx([2000.0, 1990.0])
    assert serie["u"].tolist() == pytest.approx([100.0, 50.0])
    assert set(serie["unite"]) == {"MBq"}
    assert serie["version"].tolist() == ["1", "2"]
