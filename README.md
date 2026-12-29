# MedPhysTools

Free and open-source tools for the daily work of medical physicists.

Three applications so far:

- **MedPhysNotebook**, a local laboratory notebook for quality-control measurements. It comes with a Python API, so you can read your data back with your own code.
- **MedPhysAnalysis**, which runs your own post-processing scripts on notebook pages (fits, DICOM ROIs, follow-up over time) and turns the results into a LaTeX report. The raw data are never modified: results, reports and the exact scripts used are added to the page as attachments.
- **MedPhysSuivi**, which follows each machine over time: control charts (2σ, 3σ, tolerance) built from the saved analyses, and a commented PDF review stored in the notebook.

> **French only for now.** The interface, the documentation and the Python names (`Archive`, `mesures`, `incertitude`…) only exist in French. Translations do not exist yet.

> **Early-stage project.** It is developed on Linux, and has not yet been tried on a real Windows computer or Mac. DICOM import has only been tried on synthetic files. This is not a certified medical device: check its results independently before relying on them. Patient dosimetry is out of scope.

## What MedPhysNotebook does

- **Records measurements** in free-form pages with tabs: values, tables, notes, photos, attachments, DICOM series, with optional templates.
- **Handles uncertainties and units**: GUM uncertainty budgets (with [GTC](https://github.com/MSLNZ/GTC)), including errors shared between measurements, and unit checks (with [pint](https://github.com/hgrecco/pint)).
- **Calculates**: formulas, derivatives and integrals of columns, curve fits, 2D and 3D graphs.
- **Keeps raw data traceable**: an archive is a self-contained folder with a full version history, and any change to a validated page requires a written reason.
- **Imports DICOM** as they are (phantoms, QC) or pseudonymised, and includes a viewer: linked slices, CT with dose, PET or SPECT overlay, RT structures, 1D profiles, ROIs with their statistics, annotations and SVG snapshots.
- **Opens the same viewer from Python or Jupyter** with `visualiser(...)`, and reads back the cursor position, ROIs and profiles drawn in the window.
- **Finds and shares**: search by tag, date, machine or text, and export the notebook to PDF with a linked table of contents.
- **Feeds LaTeX reports**: values, tables and figures exported with their uncertainty, conformity checks and data provenance.

It needs no server, no database to install and no open network port, so that it can suit a hospital computer.

## Getting started

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or later. The code is in the `Notebook` folder.

```bash
git clone https://github.com/gbumblebee/MedPhysTools.git
cd MedPhysTools/Notebook
uv sync
uv run medphysnotebook
```

On Windows, after `uv sync`, you can also double-click `lanceurs\windows\medphysnotebook.vbs`. On macOS, double-click `lanceurs/mac/installer_application.command` once: it puts `MedPhysNotebook.app`, with its icon, in `~/Applications` (not yet tried on a real Mac). On Linux, `lanceurs/linux/installer_lanceur.sh` adds it to the application list.

### MedPhysAnalysis and its demo

```bash
cd MedPhysTools/Analysis
uv sync
uv run python exemples/creer_demo.py            # a demo notebook and six example scripts, in ~/Demo_MedPhysAnalysis
uv run medphysanalysis ~/Demo_MedPhysAnalysis/archive ~/Demo_MedPhysAnalysis/analysis_scripts
```

The demo is generated on your computer: synthetic CT series of two phantoms, a 6 MV depth-dose curve, dose calibrator checks and a film dose map, with six example scripts (weighted fits with uncertainty bands, DICOM ROIs, 3D views, constancy over time, point exclusion). See the [guided tour](Analysis/docs/visite_guidee.md). Windows, macOS and Linux launchers are in `Analysis/lanceurs`. Reports need a recent LaTeX distribution (TeX Live or MiKTeX), which can be chosen from the *Fichier* menu.

### MedPhysSuivi and its demo

```bash
cd MedPhysTools/Suivi
uv sync
uv run python exemples/creer_demo.py            # three fictional machines, in ~/Demo_MedPhysSuivi
uv run medphyssuivi ~/Demo_MedPhysSuivi/machines.toml
```

One notebook per machine, listed in a small shared file. See the [guide](Suivi/docs/guide.md). Launchers are in `Suivi/lanceurs`.

## Examples

### In the application: a routine check

A typical session for a dose calibrator (*activimètre*) linearity check:

1. Create or open an archive, for example one per training placement.
2. Add a page, then tag it `activimetre`.
3. Type a decay table, or import it from a spreadsheet or instrument export.
4. Declare the uncertainty components, such as the source certificate or the display resolution.
5. Fit a curve, add a graph, write your notes, and validate the page.
6. Export the page to PDF. Later corrections stay visible in the history, with their reason.

### In Python: read a page back

All the examples below use real output from the fictional archive built by the tutorial.

```python
from medphystools import Archive

archive = Archive("D:/ArchiveStage1")

# Find pages by tag and date, most recent first
pages = archive.chercher(tags=["activimetre"], depuis="2026-11-01")
print(pages.identifiants)
# ['2026-11-21_linearite_0002', '2026-11-14_decroissance-tc99m_0001']

page = archive.page("2026-11-14_decroissance-tc99m_0001")
```

### Use a value with its uncertainty

```python
activity = page.mesures["activite_ref"]

print(activity)                # <activite_ref = 100 ± 2.06204 MBq (k = 2)>
print(activity.valeur)         # 100.0
print(activity.unite)          # MBq
print(activity.elargie(2))     # 2.062037827005121, the expanded uncertainty at k = 2
print(activity.en("mCi"))      # <activite_ref = 2.7027 ± 0.0557308 mCi (k = 2)>
```

### Get a table as a pandas DataFrame

```python
table = page.tableau("decroissance")
print(table[["heure", "activite"]].head(3))
#    heure  activite
# 0    0.0     100.0
# 1    1.0      89.1
# 2    2.0      79.4

print(table.attrs["unites"]["activite"])  # MBq
```

### Calculate with correlated uncertainties

Both activities below share the same source certificate. Its error cancels out in their ratio, and the calculation takes this into account:

```python
from medphystools.calculs import calculer


def read_table(name):
    return archive.lire_tableau(page.id, name)


ratio = calculer(page.contenu, "activite_ref / activite_fin", read_table)
print(f"{ratio.valeur:.4f} ± {ratio.elargie(2):.4f} (k = 2)")
# 1.9841 ± 0.0186 (k = 2)
```

### Find a file by its identifier

Give a file, a DICOM series or a photo an identifier in the *Fichiers* tab, then find it from anywhere in the archive:

```python
archive.fichier("jaszczak_1_acquis_1", tags=["tep"])   # verified path, if only one page has it
archive.chercher_fichiers("jaszczak_1_acquis_1")      # every page that has it, most recent first
page.fichiers["jaszczak_1_acquis_1"]                  # within one page
```

### Look at DICOM series from Python or Jupyter

```python
from medphystools import visualiser

v = visualiser("D:/QC/jaszczak")          # a folder: CT, PET, dose, RTSTRUCT… overlaid by frame of reference
# Draw ROIs and profiles in the window, then:
v.position_mm, v.voxel, v.coupes         # where the cursor is
v.statistiques()                          # one row per ROI: volume, mean, standard deviation…
v.tableau_profils()                       # profiles as a pandas DataFrame
v.capturer_svg("figure.svg")              # slice with editable annotations
v.exporter_rtstruct("rois.dcm")           # ROIs as an RTSTRUCT, on the slices of the image
```

In Jupyter, the window stays open while you keep working (`visualiser` turns on `%gui qt` itself). In a script, the call returns when the window is closed.

### Write a LaTeX report without copying numbers by hand

```python
from medphystools.latex import RapportLatex

r = RapportLatex()                                  # paths relative to this script
r.valeur("activite", page.mesures["activite"])      # a notebook value, with its source page
r.valeur("contraste", 0.82, 0.03)                   # value and U (k = 2 by default)
r.tableau("profil", df)                             # a DataFrame: column u_X is the uncertainty of X
r.figure("fig_profil", "figures/profil.pdf", legende="Dose profile")
r.ecrire("report/valeurs.tex", rapport="report/rapport.tex")   # also reports what changed
```

```latex
\input{valeurs}                                     % in the preamble
\mptval{activite} \mptval[k=1, relatif]{activite}   % 100,0 ± 2,0 MBq | 100,0 MBq ± 1,0 %
\mptconforme{contraste}{>=}{0.7}                    % bold red if it fails, uncertainty included
\mpttab{profil} \mptfigure{fig_profil} \mptsources  % table, figure, data provenance
```

### Review the history of a page

```python
for entry in page.historique():
    print(entry.nature, "|", entry.motif)
# création | None
# enregistrement | None
# enregistrement | None
# validation | None
# correction | Erreur de recopie sur l'activité finale
```

## Learn more

All of these are in French:

- [Guided tour: a demo notebook with one page that uses every feature](Notebook/docs/tutoriel/visite_guidee.md) (DICOM with dose and RTSTRUCT, tables, fits, calculations, notes)
- [Tutorial notebook: reading an archive from Python](Notebook/docs/tutoriel/lire_une_archive.ipynb)
- [Writing a LaTeX report with the exported values](Notebook/docs/tutoriel/rapport_latex.md), with a [complete example](Notebook/docs/tutoriel/rapport_exemple)
- [Archive file format](Notebook/src/medphystools/FORMAT.md)
- [Uncertainty calculation method](Notebook/docs/incertitudes.md)
- [Custom imports for instrument exports](Notebook/docs/imports-personnalises.md)
- [Full specification and roadmap](Notebook/docs/cahier-des-charges.md)
- MedPhysAnalysis: [guided tour](Analysis/docs/visite_guidee.md), [writing a post-processing script](Analysis/docs/guide-scripts.md), [specification](Analysis/docs/cahier-des-charges.md)
- MedPhysSuivi: [guide](Suivi/docs/guide.md), [specification](Suivi/docs/cahier-des-charges.md)

## Repository layout

```text
MedPhysTools/
├── LICENSE
├── README.md
├── Notebook/     MedPhysNotebook: application, Python package, tests and documentation
├── Analysis/     MedPhysAnalysis: application, demo generator, example scripts, tests and documentation
└── Suivi/        MedPhysSuivi: application, demo generator, tests and documentation
```

## License

[MIT](LICENSE)
