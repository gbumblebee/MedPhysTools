"""L'interface se pilote sans écran sur la démonstration : du choix du script à l'enregistrement."""

import os
from pathlib import Path

import pytest
from conftest import ids_par_tag
from PySide6.QtCore import Qt

from medphysanalysis.interface.fenetre import FenetreAnalyse
from medphysanalysis.interface.formulaires import (
    ChampCoupe,
    ChampExclusion,
    DialogueCoupe,
    DialogueExclusion,
)
from medphysanalysis.interface.vues_resultats import VueDicom, VueGraphe, VueImage
from medphysanalysis.rapport import latex_a_jour
from medphysanalysis.script import Coupe, Exclusion

CAPTURES = os.environ.get("MEDPHYSANALYSIS_CAPTURES_ECRAN")


def capture_ecran(fenetre, nom):
    """Pour relire l'interface à l'œil : MEDPHYSANALYSIS_CAPTURES_ECRAN=dossier."""
    if CAPTURES:
        Path(CAPTURES).mkdir(parents=True, exist_ok=True)
        from PySide6.QtWidgets import QApplication

        for _ in range(5):
            QApplication.processEvents()
        fenetre.grab().save(str(Path(CAPTURES) / f"{nom}.png"))


@pytest.fixture
def fenetre(qtbot, demo):
    archive, scripts, _ = demo
    fenetre = FenetreAnalyse()
    qtbot.addWidget(fenetre)
    fenetre.resize(1500, 920)
    fenetre.show()
    fenetre.definir_dossier_scripts(scripts)
    fenetre.ouvrir_archive(archive.racine)
    fenetre.messages = []
    fenetre.informer = lambda titre, texte: fenetre.messages.append(texte)
    return fenetre


def choisir(fenetre, script, tag, toutes=False):
    assert fenetre.choix.choisir_script(fenetre.choix.dossier_scripts / f"{script}.py")
    ids = ids_par_tag(fenetre.archive, tag)
    fenetre.choix.choisir_pages(ids if toutes else ids[-1:])
    fenetre.attendre_calcul()
    return ids


def titres_onglets(fenetre):
    return [fenetre.onglets.tabText(i) for i in range(fenetre.onglets.count())]


def test_linearite_du_choix_a_l_enregistrement(fenetre, qtbot):
    ids = choisir(fenetre, "activimetre_linearite", "linearite")
    assert fenetre.execution is not None and fenetre.execution.erreur is None
    assert titres_onglets(fenetre) == [
        "Entrées",
        "Paramètres",
        "Grandeurs",
        "Tableaux",
        "Graphes",
        "Figures",
        "Contrôles",
        "Rapport",
        "Enregistrer",
    ]
    # Les entrées sont toutes trouvées, sauf la facultative.
    assert fenetre.entrees.table.item(3, 4).text().startswith("–")
    capture_ecran(fenetre, "01_entrees")
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    vue = fenetre.vue_graphes.vue(0)
    assert isinstance(vue, VueGraphe)
    capture_ecran(fenetre, "02_graphes")

    # Exclusion du point aberrant : le tableau du cahier s'affiche, motif obligatoire.
    champ = fenetre.parametres.champs["exclus"]
    assert isinstance(champ, ChampExclusion)
    tableau = fenetre._lire_entree("decroissance")
    dialogue = DialogueExclusion(tableau, Exclusion(), "Points exclus")
    qtbot.addWidget(dialogue)
    dialogue.cases[4].setChecked(True)
    assert not dialogue.boutons.button(dialogue.boutons.StandardButton.Ok).isEnabled()
    dialogue.motifs[4].setText("bulle d'air")
    assert dialogue.exclusion().motifs == {4: "bulle d'air"}
    avant = fenetre.execution.resultats.grandeurs["ecart_max"].valeur
    champ.definir(dialogue.exclusion())
    champ.changement.emit()
    fenetre.attendre_calcul()
    assert fenetre.execution.resultats.grandeurs["ecart_max"].valeur < avant

    # Capture annotée, puis enregistrement une fois les contrôles cochés.
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    vue = fenetre.vue_graphes.vue(0)
    chemin = vue._chemin_capture()
    vue.ecrire_capture(chemin)
    assert fenetre.annoter_capture(vue.cle, str(chemin), annoter=False) is not None
    enregistrement = fenetre.panneau_enregistrement
    enregistrement.champ_auteur.setText("G. Test")
    enregistrement.case_rapport.setChecked(False)
    assert not enregistrement.bouton.isEnabled()
    for case in fenetre.vue_controles.cases:
        case.setChecked(True)
    assert enregistrement.bouton.isEnabled()
    fenetre.onglets.setCurrentWidget(enregistrement)
    capture_ecran(fenetre, "03_enregistrer")
    archivee = enregistrement.enregistrer()
    assert archivee is not None and archivee.id_page == ids[-1]
    assert (archivee.dossier / "captures").is_dir()
    assert fenetre.choix.liste_analyses.count() == 1

    # Relire l'analyse enregistrée : mêmes résultats, réglages repris, sans recalcul.
    fenetre.relire_analyse(fenetre.choix.analyse_courante())
    assert fenetre.analyse_lue is not None
    assert fenetre.parametres.champs["exclus"].valeur.motifs == {4: "bulle d'air"}
    assert not fenetre.panneau_enregistrement.bouton.isEnabled()
    fenetre.rejouer_analyse(fenetre.choix.analyse_courante())
    assert fenetre.messages[-1].startswith("Rejeu identique")


def test_une_entree_assignee_a_la_main(fenetre):
    choisir(fenetre, "activimetre_linearite", "linearite")
    liste = fenetre.entrees.table.cellWidget(1, 2)  # période de référence
    liste.setCurrentIndex(0)
    assert not fenetre.entrees_pretes()
    assert fenetre.onglets.en_alerte(0)
    liste.setCurrentIndex(1)
    fenetre.attendre_calcul()
    assert fenetre.entrees_pretes()


def test_scanner_images_et_dicom(fenetre, qtbot):
    choisir(fenetre, "scanner_uniformite", "uniformite")
    assert fenetre.execution.erreur is None, fenetre.execution.erreur
    assert {"Images", "DICOM", "Figures", "Graphes"} <= set(titres_onglets(fenetre))
    fenetre.onglets.setCurrentWidget(fenetre.vue_dicom)
    vue = fenetre.vue_dicom.vue(0)
    assert isinstance(vue, VueDicom)
    assert len(vue.visualiseur.rois) == 5
    assert vue.visualiseur.coupes()["axial"] == 8
    capture_ecran(fenetre, "04_dicom")
    fenetre.onglets.setCurrentWidget(fenetre.vue_images)
    for rang in range(2):
        assert isinstance(fenetre.vue_images.vue(rang), VueImage)
    capture_ecran(fenetre, "05_images")
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    fenetre.vue_graphes.liste.setCurrentRow(2)
    capture_ecran(fenetre, "06_surface_3d")

    # Le choix de coupe passe par le visualiseur du cahier.
    champ = fenetre.parametres.champs["coupe"]
    assert isinstance(champ, ChampCoupe)
    serie = fenetre._lire_entree("serie")
    dialogue = DialogueCoupe(serie, Coupe())
    qtbot.addWidget(dialogue)
    dialogue.visualiseur.aller_a_la_coupe("axial", 3)
    champ.definir(dialogue.coupe_choisie())
    fenetre.attendre_calcul()
    assert fenetre.execution.parametres["coupe"].indice == 3
    fenetre.onglets.setCurrentWidget(fenetre.parametres)
    capture_ecran(fenetre, "07_parametres")


def test_carte_de_dose_et_rapport_prepare(fenetre):
    choisir(fenetre, "carte_dose_3d", "film")
    assert fenetre.execution.erreur is None, fenetre.execution.erreur
    rapport = fenetre.panneau_rapport
    rapport.compiler(compiler_pdf=False)
    assert (rapport.dossier / "valeurs.tex").is_file()
    assert (rapport.dossier / "carte_dose_3d.tex").is_file()
    fenetre.onglets.setCurrentWidget(rapport)
    capture_ecran(fenetre, "08_rapport")


def test_constance_sur_plusieurs_pages(fenetre):
    ids = choisir(fenetre, "activimetre_constance", "linearite", toutes=True)
    assert len(fenetre.pages()) == len(ids) == 3
    assert fenetre.execution.erreur is None, fenetre.execution.erreur
    assert fenetre.execution.resultats.grandeurs["controles"].valeur == 3
    capture_ecran(fenetre, "09_constance")


def test_un_script_casse_est_explique(fenetre):
    dossier = fenetre.choix.dossier_scripts
    (dossier / "casse.py").write_text(
        "def analyser(x) -> None:\n    pass\n", encoding="utf-8"
    )
    fenetre.choix.actualiser_scripts()
    fenetre.choix.choisir_script(dossier / "casse.py")
    assert fenetre.description is None
    assert "annotation" in fenetre.panneau_script.erreur.toPlainText()


def test_la_distribution_latex_se_choisit_et_se_retient(fenetre, tmp_path):
    from test_latex_choisi import faux_latex

    from medphysanalysis import rapport
    from medphysanalysis.interface import preferences

    faux_latex(tmp_path / "TexLive" / "bin" / "windows")
    try:
        fenetre.definir_dossier_latex(tmp_path / "TexLive")
        assert preferences.lire("dossier_latex") == str(tmp_path / "TexLive")
        assert "distribution choisie" in fenetre.panneau_rapport.latex.text()
        fenetre.definir_dossier_latex(None)
        assert preferences.lire("dossier_latex") is None
        assert rapport.dossier_latex_choisi() is None or os.environ.get(
            "MEDPHYSANALYSIS_LATEX"
        )
    finally:
        rapport.definir_dossier_latex(None)


@pytest.mark.skipif(not latex_a_jour(), reason="LaTeX absent ou trop ancien")
def test_le_bouton_compile_vraiment_et_ouvre_le_pdf(fenetre, qtbot, monkeypatch):
    from PySide6.QtCore import Qt

    from medphysanalysis.interface import fenetre as module_fenetre

    ouverts = []
    monkeypatch.setattr(module_fenetre, "ouvrir_fichier", ouverts.append)
    choisir(fenetre, "activimetre_linearite", "linearite")
    rapport = fenetre.panneau_rapport
    qtbot.mouseClick(rapport.bouton_compiler, Qt.MouseButton.LeftButton)
    assert rapport.pdf is not None and rapport.pdf.is_file()
    assert ouverts == [rapport.pdf]
    assert rapport.etat.text().startswith("✓ Rapport compilé")


def test_un_script_sans_resultat_le_dit_dans_la_barre_d_etat(fenetre):
    choisir(fenetre, "activimetre_constance", "linearite")  # une seule page
    assert "⚠ Choisir au moins deux pages" in fenetre.etat.text()
    assert fenetre.panneau_rapport.vide.isVisibleTo(fenetre.panneau_rapport)


@pytest.mark.skipif(not latex_a_jour(), reason="LaTeX absent ou trop ancien")
def test_enregistrer_avec_le_rapport_joint_le_pdf(fenetre, monkeypatch):
    from medphysanalysis.interface import fenetre as module_fenetre

    monkeypatch.setattr(module_fenetre, "ouvrir_fichier", lambda _chemin: None)
    choisir(fenetre, "rendement_profondeur", "rendement")
    for case in fenetre.vue_controles.cases:
        case.setChecked(True)
    enregistrement = fenetre.panneau_enregistrement
    enregistrement.champ_auteur.setText("G. Test")
    assert enregistrement.case_rapport.isChecked()
    archivee = enregistrement.enregistrer()
    assert archivee is not None, enregistrement.etat.text()
    assert (archivee.dossier / "rapport" / "rendement_profondeur.pdf").is_file()


def test_les_nouveaux_exemples_s_affichent(fenetre):
    choisir(fenetre, "scanner_linearite_hu", "HU")
    assert fenetre.execution.erreur is None, fenetre.execution.erreur
    fenetre.onglets.setCurrentWidget(fenetre.vue_dicom)
    assert len(fenetre.vue_dicom.vue(0).visualiseur.rois) == 8
    capture_ecran(fenetre, "10_hu_dicom")
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    assert isinstance(fenetre.vue_graphes.vue(0), VueGraphe)
    capture_ecran(fenetre, "11_hu_courbe")
    fenetre.onglets.setCurrentWidget(fenetre.vue_tableaux)
    capture_ecran(fenetre, "12_hu_tableau")

    choisir(fenetre, "rendement_profondeur", "rendement")
    assert fenetre.execution.erreur is None, fenetre.execution.erreur
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    fenetre.vue_graphes.liste.setCurrentRow(1)
    capture_ecran(fenetre, "13_pdd_maximum")
    fenetre.onglets.setCurrentWidget(fenetre.vue_grandeurs)
    capture_ecran(fenetre, "14_pdd_grandeurs")


def test_les_scripts_sont_ranges_en_arbre_et_se_cherchent(fenetre):
    arbre = fenetre.choix.liste_scripts
    racines = [arbre.topLevelItem(i).text(0) for i in range(arbre.topLevelItemCount())]
    assert racines == ["Médecine nucléaire", "Radiologie", "Radiothérapie"]
    scanner = arbre.topLevelItem(1).child(0)
    assert scanner.text(0) == "Scanner" and scanner.childCount() == 2
    capture_ecran(fenetre, "15_arbre_scripts")

    fenetre.choix.recherche_scripts.setText("rendement")
    visibles = [i for i in fenetre.choix._scripts() if not i.isHidden()]
    assert [i.text(0) for i in visibles] == [
        "Accélérateur — rendement en profondeur (PDD)"
    ]
    assert arbre.topLevelItem(0).isHidden() and not arbre.topLevelItem(2).isHidden()
    fenetre.choix.recherche_scripts.clear()
    assert not arbre.topLevelItem(0).isHidden()
    # Un dossier ne se choisit pas : seuls les scripts sont sélectionnables.
    assert not arbre.topLevelItem(0).flags() & Qt.ItemFlag.ItemIsSelectable


def cliquer_sur_le_point(vue, rang):
    """Un vrai clic matplotlib sur le point `rang` de la première série."""
    from matplotlib.backend_bases import MouseEvent

    canevas = vue.toile.canevas
    canevas.draw()
    x = vue.graphe.x.valeurs[rang]
    y = vue.graphe.series[0].valeurs[rang]
    px, py = vue.toile.axes.transData.transform((x, y))
    evenement = MouseEvent("button_press_event", canevas, px, py, button=1)
    canevas.callbacks.process("button_press_event", evenement)


def test_un_clic_sur_un_point_l_exclut_puis_le_reintegre(fenetre, monkeypatch):
    choisir(fenetre, "rendement_profondeur", "rendement")
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    vue = fenetre.vue_graphes.vue(0)
    assert vue.aide_exclusion.isVisibleTo(vue)
    profondeurs = list(vue.graphe.x.valeurs)
    rang = profondeurs.index(120.0)  # le point aberrant de la démo
    avant = fenetre.execution.resultats.grandeurs["mu_eff"].valeur

    questions = []
    monkeypatch.setattr(
        fenetre, "demander_motif", lambda q: questions.append(q) or "bulle d'air"
    )
    cliquer_sur_le_point(vue, rang)
    fenetre.attendre_calcul()
    assert "ligne" in questions[0] and "120" in questions[0]
    exclusion = fenetre.execution.parametres["exclus"]
    assert dict(exclusion.motifs) == {rang: "bulle d'air"}
    assert fenetre.execution.resultats.grandeurs["mu_eff"].valeur != avant
    # Le point est toujours sur le graphe, marqué « exclu », et le même graphe reste affiché.
    vue = fenetre.vue_graphes.pile.currentWidget()
    assert list(vue.graphe.x.valeurs) == profondeurs
    assert vue.graphe.points_exclus[rang]
    assert "exclu" in [t.get_text() for t in vue.toile.axes.texts]
    assert fenetre.parametres.champs["exclus"].valeur.nombre == 1
    capture_ecran(fenetre, "16_point_exclu")

    # Un clic sur le point exclu le réintègre, après confirmation.
    monkeypatch.setattr(fenetre, "confirmer", lambda _q: True)
    cliquer_sur_le_point(vue, rang)
    fenetre.attendre_calcul()
    assert fenetre.execution.parametres["exclus"].nombre == 0
    assert abs(fenetre.execution.resultats.grandeurs["mu_eff"].valeur - avant) < 1e-12


def test_un_clic_sans_motif_ne_change_rien(fenetre, monkeypatch):
    choisir(fenetre, "activimetre_linearite", "linearite")
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    vue = fenetre.vue_graphes.vue(0)
    monkeypatch.setattr(fenetre, "demander_motif", lambda _q: None)
    cliquer_sur_le_point(vue, 2)
    fenetre.attendre_calcul()
    assert fenetre.execution.parametres["exclus"].nombre == 0


def test_un_clic_exclut_un_controle_du_suivi(fenetre, monkeypatch):
    choisir(fenetre, "activimetre_constance", "linearite", toutes=True)
    fenetre.onglets.setCurrentWidget(fenetre.vue_graphes)
    vue = fenetre.vue_graphes.vue(0)
    assert vue.graphe.exclusion == "exclus"
    questions = []
    monkeypatch.setattr(
        fenetre, "demander_motif", lambda q: questions.append(q) or "source mal placée"
    )
    cliquer_sur_le_point(vue, 1)
    fenetre.attendre_calcul()
    assert "14/11/2026" in questions[0]
    assert dict(fenetre.execution.parametres["exclus"].motifs) == {
        1: "source mal placée"
    }
    assert fenetre.execution.resultats.grandeurs["controles"].valeur == 2
    vue = fenetre.vue_graphes.pile.currentWidget()
    assert list(vue.graphe.points_exclus) == [False, True, False]
    capture_ecran(fenetre, "17_controle_exclu")


def test_les_scripts_proposes_s_executent_en_groupe(fenetre, qtbot):
    choix = fenetre.choix
    assert choix.liste_proposes.count() == 0  # aucune page choisie
    choix.choisir_pages(ids_par_tag(fenetre.archive, "uniformite")[-1:])
    assert [p.description.nom for p in choix.proposes()] == ["scanner_uniformite"]
    assert choix.bouton_executer_proposes.isEnabled()
    # Décoché : rien à exécuter.
    choix.cocher_proposes(False)
    assert not choix.bouton_executer_proposes.isEnabled()
    choix.cocher_proposes(True)

    choix.bouton_executer_proposes.click()
    qtbot.waitUntil(lambda: bool(fenetre.resultats_groupe), timeout=120000)
    assert [r.reussi for r in fenetre.resultats_groupe] == [True]
    assert choix.liste_proposes.item(0).text().startswith("✓")
    assert "1 script(s) réussi(s)" in fenetre.etat.text()

    # Double-clic : le script s'ouvre, ses résultats viennent du cache.
    choix._ouvrir_propose(choix.liste_proposes.item(0))
    fenetre.attendre_calcul()
    assert fenetre.description.nom == "scanner_uniformite"
    assert fenetre.execution is not None and fenetre.execution.depuis_cache
    # La liste garde le résultat groupé et les cases tant que les pages ne changent pas.
    assert choix.liste_proposes.item(0).text().startswith("✓")
    capture_ecran(fenetre, "20_scripts_proposes")
    choix.choisir_pages(ids_par_tag(fenetre.archive, "rendement")[-1:])
    assert not any(
        choix.liste_proposes.item(i).text().startswith("✓")
        for i in range(choix.liste_proposes.count())
    )


def test_une_page_de_linearite_propose_plusieurs_scripts(fenetre):
    choix = fenetre.choix
    choix.choisir_pages(ids_par_tag(fenetre.archive, "linearite"))
    noms = [p.description.nom for p in choix.proposes()]
    assert "activimetre_linearite" in noms
    assert all(n.startswith("activimetre") for n in noms)
