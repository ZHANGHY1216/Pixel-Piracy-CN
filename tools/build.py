"""Build the Windows patch from a player's unmodified Steam installation (Python 3.9+)."""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
from delta import Delta, patch_unity
from managed import patch_methods
from templates import patch_templates
from tutorial_art import patch_tutorial_art
from promo import patch_promo

ROOT = Path(__file__).resolve().parents[1]
TR = ROOT / "translations"
BUILD = "12894221"
HASHES = {
    "Mods/Translations/English.xml":"ec71939cf760c15f5d3052bf5bafeaffcfda87c7ffe1d62fadaacee4ce411ae5",
    "PixelPiracy_Data/Managed/Assembly-CSharp.dll":"0aa2b74948be0671730ab818b9f8d5a1ff4f49b6bb776434531725deb07f8b20",
    "PixelPiracy_Data/level0":"9d79d1d1787469dd8b0a9a10b5ebd26fcf8cfc57589f56376dfd92045ecbd39b",
    "PixelPiracy_Data/level1":"e73b4a9e492baa147e70c68617acf1b3a696dbd77cb1c2fa92be8cbede1a7073",
    "PixelPiracy_Data/resources.assets":"e0a383e683d7a9acce951539561e5e4f43844cf5316db19b10c0a66e28dd732d",
    "PixelPiracy_Data/sharedassets0.assets":"0d64616e9abe33b4dc8003ea68cf9a682c5d404e3a783cf69f7c4197385aef06",
    "PixelPiracy_Data/sharedassets1.assets":"f69178aba82d59b17b5eebaf89fa8e6cb44e2bfe8f2aeabbf8dac418677f70f2",
    "PixelPiracy_Data/sharedassets2.assets":"263a2939b7ec5a0752332931252cf6d59c10ef4846e2963dec828f0d1f82ee91",
}
# Give the patch its own language preference. Removing it restores the user's choice.
PREFS = [
    ["060011f2","0212","PixelPiracy_CurrentLanguage","PixelPiracyCN_CurrentLanguage"],
    ["060011f3","0011","PixelPiracy_CurrentLanguage","PixelPiracyCN_CurrentLanguage"],
    ["060011f2","0217","English","Chinese"], ["060011f2","0230","English","Chinese"],
]
TOKENS = re.compile(r"\{\d+(?:[^}]*)\}|@[A-Za-z_]+|\[(?:[0-9a-fA-F]{6,8}|-|X|/?[ibu])\]")
def read(name):
    return json.loads((TR / name).read_text("utf-8-sig"))

def validate_xml(game):
    english = game / "Mods/Translations/English.xml"
    if hashlib.sha256(english.read_bytes()).hexdigest() != HASHES["Mods/Translations/English.xml"]:
        raise ValueError("The English source is not the supported build")
    en = ET.parse(english).findall("String")
    zh = ET.parse(TR / "Chinese.xml").findall("String")
    if len(en) != 1916 or [v.get("Key") for v in en] != [v.get("Key") for v in zh]:
        raise ValueError("Translation keys or order differ from the installed English table")
    for original, translated in zip(en, zh):
        source, target = original.text or "", translated.text or ""
        if bool(source) != bool(target) or Counter(TOKENS.findall(source)) != Counter(TOKENS.findall(target)):
            raise ValueError(f"Missing translation or changed token at {original.get('Key')}")

def compile_patch(game):
    validate_xml(game)
    assets, labels, fonts = (read(n) for n in ("assets.json", "labels.json", "font-links.json"))
    rows = sum((read(name) for name in ("game-literals.json","story-literals.json","ui-literals.json")),[])
    extra_keys = {"wep":"近战武器","r wep":"远程武器","passive":"被动道具",
                  "SE_UNHEALTHY":"有损健康","SE_GODLIKE":"神一般的力量","SE_STATUS EFFECT":"状态效果"}
    files = []
    for name in sorted({row[0] for row in labels} | {x["file"] for x in fonts} | {"sharedassets1.assets","resources.assets"}):
        p = Delta(game,"PixelPiracy_Data/"+name)
        try:
            if name == "resources.assets":
                extra_keys.update(patch_templates(p,read("template-attributes.json"),read("template-aliases.json")))
            if name == "sharedassets1.assets":
                patch_tutorial_art(p)
                patch_promo(p)
            patch_unity(p, assets if name=="sharedassets1.assets" else {},
                        [x for x in labels if x[0]==name], [x for x in fonts if x["file"]==name])
            files.append(p.manifest())
        finally: p.close()
    p = Delta(game,"PixelPiracy_Data/Managed/Assembly-CSharp.dll")
    try:
        patch_methods(p, rows+PREFS)
        files.append(p.manifest())
    finally: p.close()
    for entry in files:
        if entry["before"] != HASHES[entry["path"]]:
            raise ValueError("Unsupported or modified game file: "+entry["path"])
    tree=ET.parse(TR/"Chinese.xml")
    existing={s.get("Key") for s in tree.getroot().findall("String")}
    for key,value in extra_keys.items():
        if key in existing: raise ValueError(f"Duplicate extended key: {key}")
        ET.SubElement(tree.getroot(),"String",Key=key).text=value
    ET.indent(tree,space="  ")
    xml = ET.tostring(tree.getroot(),encoding="utf-8",xml_declaration=True)
    return {"build":BUILD, "xml_hash": hashlib.sha256(xml).hexdigest(),"files":files}, xml

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game",type=Path)
    parser.add_argument("--out",type=Path,default=ROOT/"dist")
    args=parser.parse_args()
    manifest, xml=compile_patch(args.game)
    # Bulk pixel data goes into a separate member; Windows PowerShell 5.1 can
    # stream it from disk without deserializing tens of MB of Base64 into RAM.
    pixels=bytearray()
    for target in manifest["files"]:
        for edit in target["edits"]:
            if len(edit[1]) > 8192:
                raw=base64.b64decode(edit[1],validate=True)
                edit[1:]=[len(pixels),len(raw)]
                pixels.extend(raw)
    manifest["pixel_hash"]=hashlib.sha256(pixels).hexdigest()
    package = {"patch.json":json.dumps(manifest,separators=(",",":")).encode("ascii"),
               "Chinese.xml":xml,"pixels.dat":pixels}
    for name in ("Install.ps1","Install.cmd","Uninstall.cmd","README.md"):
        package[name]=(ROOT/name).read_bytes()
    args.out.mkdir(exist_ok=True,parents=True)
    output=args.out/f"Pixel-Piracy-CN-{BUILD}.zip"
    with ZipFile(output,"w") as archive:
        for name,data in sorted(package.items()):
            info=ZipInfo(name,(2026,12,1,0,0,0));info.compress_type=ZIP_DEFLATED
            archive.writestr(info,data)
    print(output)
    print("SHA256",hashlib.sha256(output.read_bytes()).hexdigest())
if __name__=="__main__":
    main()

