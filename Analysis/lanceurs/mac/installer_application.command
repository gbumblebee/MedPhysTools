#!/bin/sh
# Crée MedPhysAnalysis.app, avec son logo, dans le dossier Applications de l'utilisateur.
# Double-cliquer sur ce fichier dans le Finder, après un premier « uv sync » dans le dossier
# Analysis. L'application lance le Python de ce dossier : ne pas déplacer le dossier ensuite,
# ou relancer ce script.
# Pour la retirer : mettre ~/Applications/MedPhysAnalysis.app à la corbeille.
set -eu
racine=$(cd "$(dirname "$0")/../.." && pwd)
dossier="${MEDPHYSANALYSIS_APPLICATIONS:-$HOME/Applications}"
application="$dossier/MedPhysAnalysis.app"
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$racine/pyproject.toml" | head -n 1)

rm -rf "$application"
mkdir -p "$application/Contents/MacOS" "$application/Contents/Resources"
cp "$racine/src/medphysanalysis/interface/ressources/logo.icns" \
    "$application/Contents/Resources/logo.icns"

cat > "$application/Contents/Info.plist" <<FIN
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>MedPhysAnalysis</string>
    <key>CFBundleDisplayName</key>
    <string>MedPhysAnalysis</string>
    <key>CFBundleIdentifier</key>
    <string>io.github.gbumblebee.medphysanalysis</string>
    <key>CFBundleExecutable</key>
    <string>medphysanalysis</string>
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
cat > "$application/Contents/MacOS/medphysanalysis" <<FIN
#!/bin/sh
racine="$racine"
journal="\$HOME/Library/Logs/medphysanalysis_journal.txt"
python="\$racine/.venv/bin/python"
alerter() {
    osascript -e "display alert \"MedPhysAnalysis\" message \"\$1\" as critical" >/dev/null 2>&1
}
if [ ! -x "\$python" ]; then
    alerter "Python est introuvable dans \$racine. Dans ce dossier, lancer une fois : uv sync"
    exit 1
fi
mkdir -p "\$(dirname "\$journal")"
cd "\$racine" || exit 1
"\$python" -m medphysanalysis.interface.application > "\$journal" 2>&1
code=\$?
if [ "\$code" -ne 0 ]; then
    alerter "MedPhysAnalysis s'est arrêté sur une erreur (code \$code). Le détail est dans \$journal"
fi
exit "\$code"
FIN
chmod +x "$application/Contents/MacOS/medphysanalysis"

# Le Finder et le Dock relisent l'icône d'une application modifiée.
touch "$application"
echo "MedPhysAnalysis est dans $dossier : il apparaît dans le Launchpad et Spotlight."
