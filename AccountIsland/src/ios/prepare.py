"""Create an offline Xcode application with no package or network dependencies."""
from pathlib import Path
import json
import plistlib
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from build import native_page, web


def generate():
    (HERE / "ui.html").write_bytes(native_page(web(), "ios").encode())
    objects = {}

    def obj(isa, **data):
        key = f"{len(objects)+1:024X}"
        objects[key] = dict(isa=isa, **data)
        return key

    def ref(name, kind):
        return obj("PBXFileReference", path=name, lastKnownFileType=kind, sourceTree="<group>")

    source = ref("AccountIsland.swift", "sourcecode.swift")
    html = ref("ui.html", "text.html")
    app = obj("PBXFileReference", explicitFileType="wrapper.application", path="AccountIsland.app",
              includeInIndex="0", sourceTree="BUILT_PRODUCTS_DIR")
    product_group = obj("PBXGroup", name="Products", children=[app], sourceTree="<group>")
    resources = [html]
    if sys.platform == "darwin":
        catalog = HERE / "Assets.xcassets"
        icons = catalog / "AppIcon.appiconset"
        icons.mkdir(parents=True, exist_ok=True)
        info = {"version": 1, "author": "xcode"}
        (catalog / "Contents.json").write_text(json.dumps({"info": info}))
        images = [dict(filename="AppIcon.png", idiom="universal", platform="ios", size="1024x1024")]
        (icons / "Contents.json").write_text(json.dumps({"info": info, "images": images}))
        subprocess.run(["sips","-z","1024","1024",str(HERE.parent/"source/iphone/icon-512.png"),
                        "--out",str(icons/"AppIcon.png")], check=True)
        resources.append(ref("Assets.xcassets","folder.assetcatalog"))
    group = obj("PBXGroup", sourceTree="<group>", children=[source,*resources,product_group])

    def phase(kind, files):
        return obj("PBX"+kind+"BuildPhase", buildActionMask="2147483647", runOnlyForDeploymentPostprocessing="0",
                   files=[obj("PBXBuildFile",fileRef=f) for f in files])

    def settings(**values):
        configs = [obj("XCBuildConfiguration", name=name, buildSettings=values) for name in ("Debug","Release")]
        return obj("XCConfigurationList", buildConfigurations=configs, defaultConfigurationName="Release",
                   defaultConfigurationIsVisible="0")

    config = settings(PRODUCT_BUNDLE_IDENTIFIER="app.accountisland.preview", PRODUCT_NAME="AccountIsland",
                      INFOPLIST_KEY_CFBundleDisplayName="号屿", GENERATE_INFOPLIST_FILE="YES",
                      INFOPLIST_KEY_NSFaceIDUsageDescription="验证身份后显示或复制本机账号信息。",
                      INFOPLIST_KEY_NSCameraUsageDescription="拍摄自定义头像或封面。",
                      INFOPLIST_KEY_NSPhotoLibraryUsageDescription="选择自定义头像或封面。",
                      INFOPLIST_KEY_UILaunchScreen_Generation="YES",
                      INFOPLIST_KEY_UIApplicationSceneManifest_Generation="YES",
                      ASSETCATALOG_COMPILER_APPICON_NAME="AppIcon", SWIFT_VERSION="5.0",
                      CODE_SIGN_STYLE="Automatic", CURRENT_PROJECT_VERSION="1", MARKETING_VERSION="1.3.0",
                      TARGETED_DEVICE_FAMILY="1", SUPPORTS_MACCATALYST="NO")
    target = obj("PBXNativeTarget", name="AccountIsland", productName="AccountIsland",
                 productReference=app, productType="com.apple.product-type.application",
                 buildConfigurationList=config, buildRules=[], dependencies=[],
                 buildPhases=[phase("Sources",[source]),phase("Frameworks",[]),phase("Resources",resources)])
    project = obj("PBXProject", compatibilityVersion="Xcode 14.0", mainGroup=group,
                  buildConfigurationList=settings(SDKROOT="iphoneos", IPHONEOS_DEPLOYMENT_TARGET="16.0",
                                                  CLANG_ENABLE_MODULES="YES", ONLY_ACTIVE_ARCH="NO"),
                  developmentRegion="zh-Hans", knownRegions=["zh-Hans","en","Base"],
                  productRefGroup=product_group, projectDirPath="", projectRoot="", targets=[target])
    directory = HERE / "AccountIsland.xcodeproj"
    directory.mkdir(exist_ok=True)
    (directory/"project.pbxproj").write_bytes(plistlib.dumps(dict(archiveVersion="1",classes={},
        objectVersion="56",objects=objects,rootObject=project)))

if __name__ == "__main__":
    generate()
