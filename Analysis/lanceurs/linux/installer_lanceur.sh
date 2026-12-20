#!/bin/sh
# Ajoute MedPhysAnalysis, avec son logo, à la liste des applications de l'utilisateur.
# Pour le retirer : rm ~/.local/share/applications/medphysanalysis.desktop
set -eu
racine=$(cd "$(dirname "$0")/../.." && pwd)
dossier="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$dossier"
cat > "$dossier/medphysanalysis.desktop" <<FIN
[Desktop Entry]
Type=Application
Name=MedPhysAnalysis
Comment=Post-traitement des CQ du cahier de labo MedPhysNotebook
Exec="$racine/.venv/bin/medphysanalysis"
Icon=$racine/src/medphysanalysis/interface/ressources/logo.png
Terminal=false
Categories=Science;
StartupWMClass=medphysanalysis
FIN
echo "MedPhysAnalysis ajouté à la liste des applications : $dossier/medphysanalysis.desktop"
