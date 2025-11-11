from setuptools import setup

APP = ['main.py']
OPTIONS = {
    # 'argv_emulation': True,        # nhận file drop vào app, dùng cho app GUI
    # 'includes': [],                # nếu có import động thì điền vào đây
    # 'iconfile': 'app.icns',      # nếu có icon
    'plist': {'CFBundleName': 'MyApp', 'LSUIElement': True}, # tuỳ chọn
    'excludes': [
        'pip', 'setuptools', 'wheel', 'pkg_resources', 'distutils'
    ],
}

setup(
    app=APP,
    options={'py2app': OPTIONS},
    setup_requires=['py2app'],
)