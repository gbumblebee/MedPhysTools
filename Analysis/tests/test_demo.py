"""La démonstration se crée et ses scripts se décrivent."""

from conftest import ids_par_tag

from medphysanalysis.declaration import lire_script, lister_scripts


def test_la_demo_contient_les_pages_attendues(demo):
    archive, scripts, _ = demo
    assert len(ids_par_tag(archive, "linearite")) == 3
    assert len(ids_par_tag(archive, "scanner")) == 2
    assert len(ids_par_tag(archive, "rendement")) == 1
    assert len(ids_par_tag(archive, "film")) == 1
    assert (scripts / "activimetre_linearite.py").is_file()


def test_chaque_script_de_la_demo_se_decrit(demo):
    _, scripts, _ = demo
    for chemin in lister_scripts(scripts):
        description = lire_script(chemin)
        assert description.titre
