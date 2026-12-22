# Compile l'APK AndroidDesk sans Gradle : aapt2 -> javac -> d8 -> zipalign -> apksigner.
# Outils attendus dans ..\tools : jdk\<version>, android-sdk\build-tools\<version>,
# android-sdk\platforms\android-30\android.jar.
param([switch]$Install)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$root = Split-Path $here
$jdk = (Get-ChildItem "$root\tools\jdk" -Directory | Select-Object -First 1).FullName
$bt = (Get-ChildItem "$root\tools\android-sdk\build-tools" -Directory | Sort-Object Name | Select-Object -Last 1).FullName
$jar = "$root\tools\android-sdk\platforms\android-30\android.jar"
$python = "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"
foreach ($p in $jdk, $bt, $jar, $python) { if (-not $p -or -not (Test-Path $p)) { throw "Outil introuvable : $p" } }
$env:JAVA_HOME = $jdk
$env:PATH = "$jdk\bin;$env:PATH"

function Invoke-Tool([string]$Name, [scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Name : echec (code $LASTEXITCODE)" }
}

$out = "$here\build"
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory -Force "$out\classes", "$out\dex" | Out-Null

Invoke-Tool 'aapt2 compile' { & "$bt\aapt2.exe" compile --dir "$here\res" -o "$out\res.zip" }
Invoke-Tool 'aapt2 link' { & "$bt\aapt2.exe" link -o "$out\unaligned.apk" -I $jar --manifest "$here\AndroidManifest.xml" -A "$here\assets" "$out\res.zip" }

$sources = (Get-ChildItem "$here\src" -Recurse -Filter *.java).FullName
Invoke-Tool 'javac' { & "$jdk\bin\javac.exe" -source 8 -target 8 -Xlint:-options -encoding UTF-8 -cp $jar -d "$out\classes" $sources }
$classes = (Get-ChildItem "$out\classes" -Recurse -Filter *.class).FullName
Invoke-Tool 'd8' { & "$bt\d8.bat" --lib $jar --min-api 26 --output "$out\dex" $classes }

# Ajout de classes.dex sans toucher aux autres fichiers de l'APK (resources.arsc doit rester sans compression).
Invoke-Tool 'ajout du dex' { & $python -I -c "import sys,zipfile; zipfile.ZipFile(sys.argv[1],'a',zipfile.ZIP_DEFLATED).write(sys.argv[2],'classes.dex')" "$out\unaligned.apk" "$out\dex\classes.dex" }
Invoke-Tool 'zipalign' { & "$bt\zipalign.exe" -f -p 4 "$out\unaligned.apk" "$out\aligned.apk" }

# Signature locale, la meme d'un build au suivant pour pouvoir installer les mises a jour.
# (Pas d'accents dans ce fichier : Windows PowerShell 5.1 lit les .ps1 sans BOM en ANSI.)
$ks = "$here\debug.keystore"
if (-not (Test-Path $ks)) {
    Invoke-Tool 'keytool' { & "$jdk\bin\keytool.exe" -genkeypair -keystore $ks -storepass android -keypass android -alias androiddesk -keyalg RSA -keysize 2048 -validity 10000 -dname 'CN=AndroidDesk' }
}
Invoke-Tool 'apksigner' { & "$bt\apksigner.bat" sign --ks $ks --ks-pass pass:android --key-pass pass:android --out "$out\AndroidDesk.apk" "$out\aligned.apk" }
"APK : $out\AndroidDesk.apk"

if ($Install) {
    Invoke-Tool 'adb install' { & "$root\tools\platform-tools\adb.exe" install -r "$out\AndroidDesk.apk" }
}
