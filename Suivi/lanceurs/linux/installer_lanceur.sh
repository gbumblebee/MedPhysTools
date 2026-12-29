#!/bin/sh
# Ajoute MedPhysSuivi, avec son logo, à la liste des applications de l'utilisateur.
# Pour le retirer : rm ~/.local/share/applications/medphyssuivi.desktop
set -eu
racine=$(cd "$(dirname "$0")/../.." && pwd)
dossier="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$dossier"
cat > "$dossier/medphyssuivi.desktop" <<FIN
[Desktop Entry]
Type=Application
Name=MedPhysSuivi
Comment=Suivi des machines dans le temps, à partir des cahiers MedPhysNotebook
Exec="$racine/.venv/bin/medphyssuivi"
Icon=$racine/src/medphyssuivi/interface/ressources/logo.png
Terminal=false
Categories=Science;
StartupWMClass=medphyssuivi
FIN
echo "MedPhysSuivi ajouté à la liste des applications : $dossier/medphyssuivi.desktop"
