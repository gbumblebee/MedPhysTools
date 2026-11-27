#!/bin/sh
# Crée MedPhysNotebook.app, avec son logo, dans le dossier Applications de l'utilisateur.
# Double-cliquer sur ce fichier dans le Finder, après un premier « uv sync » dans le dossier
# Notebook. L'application lance le Python de ce dossier : ne pas déplacer le dossier ensuite,
# ou relancer ce script.
# Pour la retirer : mettre ~/Applications/MedPhysNotebook.app à la corbeille.
set -eu
racine=$(cd "$(dirname "$0")/../.." && pwd)
dossier="${MEDPHYSNOTEBOOK_APPLICATIONS:-$HOME/Applications}"
application="$dossier/MedPhysNotebook.app"
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$racine/pyproject.toml" | head -n 1)

rm -rf "$application"
mkdir -p "$application/Contents/MacOS" "$application/Contents/Resources"
cp "$racine/src/medphystools/interface/ressources/logo.icns" \
    "$application/Contents/Resources/logo.icns"

cat > "$application/Contents/Info.plist" <<FIN
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>MedPhysNotebook</string>
    <key>CFBundleDisplayName</key>
    <string>MedPhysNotebook</string>
    <key>CFBundleIdentifier</key>
    <string>io.github.gbumblebee.medphysnotebook</string>
    <key>CFBundleExecutable</key>
    <string>medphysnotebook</string>
    <key>CFBundleIconFile</key>
    <string>logo.icns</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>$version</string>
    <key>NSHighResolutionCapable</key>
    <true/>
</dict>
</plist>
FIN

# Le programme de l'application : lance le Python du dossier, sans fenêtre de Terminal.
# Ses messages vont dans un journal, montré si le programme s'arrête sur une erreur.
cat > "$application/Contents/MacOS/medphysnotebook" <<FIN
#!/bin/sh
racine="$racine"
journal="\$HOME/Library/Logs/medphysnotebook_journal.txt"
python="\$racine/.venv/bin/python"
alerter() {
    osascript -e "display alert \"MedPhysNotebook\" message \"\$1\" as critical" >/dev/null 2>&1
}
if [ ! -x "\$python" ]; then
    alerter "Python est introuvable dans \$racine. Dans ce dossier, lancer une fois : uv sync"
    exit 1
fi
mkdir -p "\$(dirname "\$journal")"
cd "\$racine" || exit 1
"\$python" -m medphystools.interface.application > "\$journal" 2>&1
code=\$?
if [ "\$code" -ne 0 ]; then
    alerter "MedPhysNotebook s'est arrêté sur une erreur (code \$code). Le détail est dans \$journal"
fi
exit "\$code"
FIN
chmod +x "$application/Contents/MacOS/medphysnotebook"

# Le Finder et le Dock relisent l'icône d'une application modifiée.
touch "$application"
echo "MedPhysNotebook est dans $dossier : il apparaît dans le Launchpad et Spotlight."
