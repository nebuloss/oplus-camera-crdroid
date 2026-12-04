"""Patch functions checked against the recorded diffs in diffs/.

Each diff holds, for every file it touches, the lines before and after its patch (plus a few lines
of context). The "before" fragments are written to a temporary tree, the patch function runs on
it, and the result must equal the "after" fragments. Patches whose anchors lie outside a diff's
context lines can't be checked this way and are listed in NEEDS_FULL_SOURCE.

    python3 -m unittest discover -s tests
"""

import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'tools'))
import patches as P  # noqa: E402

# Checked by tools/make_diffs.py instead, which runs every patch on a full decode of the stock file.
NEEDS_FULL_SOURCE = {
    'camera_blur_seginit_guard',
    'camera_defer_ufs_probe',
    'camera_gallery_fallback',
    'sdk_session_package_tag',
    'camera_no_telemetry',  # anchors on method headers far above the changed lines
    'camera_hide_dead_settings',  # checks the namespace declared at the top of the file
    'camera_scoped_props',  # checks every file that names the property
    'stubs_scoped_props',  # adds a new class file
    'stubs_framework_classes',  # adds new class files
    'sdk_facebeauty_path',  # checks the whole getCameraAppLibDirectory method
}


def parse_diff(path):
    """{file: (before, after)} from a unified diff; hunks are separated by a blank line."""
    files, cur = {}, None
    for line in path.read_text(encoding='utf-8', errors='surrogateescape').split('\n'):
        if line.startswith('diff --git'):
            cur = None
        elif line.startswith('+++ b/'):
            cur = line[6:]
            files[cur] = ([], [])
        elif cur and line.startswith('@@'):
            for side in files[cur]:
                side.append('\n')
        elif cur and line[:1] in (' ', '-', '+') and not line.startswith(('---', '+++')):
            if line[0] in ' -':
                files[cur][0].append(line[1:] + '\n')
            if line[0] in ' +':
                files[cur][1].append(line[1:] + '\n')
    return {f: (''.join(a), ''.join(b)) for f, (a, b) in files.items()}


def apply(fn, before):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for f, text in before.items():
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(text, encoding='utf-8', errors='surrogateescape', newline='')
        fn(root)
        return {f: (root / f).read_text(encoding='utf-8', errors='surrogateescape') for f in before}


class RecordedDiffs(unittest.TestCase):
    def test_patches_reproduce_their_diffs(self):
        diffs = sorted((REPO / 'diffs').glob('*/*.diff'))
        self.assertTrue(diffs)
        checked = 0
        for diff in diffs:
            name = re.sub(r'^\d+-', '', diff.stem)
            if name in NEEDS_FULL_SOURCE:
                continue
            with self.subTest(diff=f'{diff.parent.name}/{diff.name}'):
                files = parse_diff(diff)
                result = apply(getattr(P, name), {f: b for f, (b, _) in files.items()})
                for f, (_, after) in files.items():
                    self.assertEqual(result[f], after, f)
                checked += 1
        self.assertGreaterEqual(checked, 9)


class RestrictExportedComponents(unittest.TestCase):
    def manifest(self):
        files = parse_diff(REPO / 'diffs/app/04-strip_oem_component_permissions.diff')
        return files['AndroidManifest.xml'][1]

    def test_only_the_listed_components_change(self):
        before = self.manifest()
        after = apply(P.restrict_exported_components, {'AndroidManifest.xml': before})['AndroidManifest.xml']
        changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
        self.assertEqual(len(changed), len(P.INTERNAL_COMPONENTS))
        for a, b in changed:
            self.assertEqual(a.replace('android:exported="true"', 'android:exported="false"'), b)
        for name in P.INTERNAL_COMPONENTS:
            self.assertIn(f'android:name="{name}"', ''.join(b for _, b in changed))

    def test_running_twice_changes_nothing_more(self):
        once = apply(P.restrict_exported_components, {'AndroidManifest.xml': self.manifest()})
        twice = apply(P.restrict_exported_components, once)
        self.assertEqual(once, twice)

    def test_missing_component_fails_loudly(self):
        with self.assertRaises(ValueError):
            apply(P.restrict_exported_components, {'AndroidManifest.xml': '<manifest/>'})


class FailLoudly(unittest.TestCase):
    def test_manifest_without_oem_permissions_stops_the_build(self):
        with self.assertRaises(ValueError):
            apply(P.strip_oem_component_permissions, {'AndroidManifest.xml': '<manifest>\n</manifest>\n'})

    def test_anim_level_read_not_redirected_stops_the_build(self):
        read = (
            '    const-string %s, "android.os.SystemProperties"\n\n    .line 7\n'
            '    invoke-static {v1}, Ljava/lang/Class;->forName(Ljava/lang/String;)Ljava/lang/Class;\n'
            '    const-string v2, "persist.sys.oplus.anim_level"\n'
        )
        wrapper = (
            '    const-string v0, "persist.sys.oplus.anim_level"\n'
            '    invoke-static {v0, v1}, Lcom/oplus/wrapper/os/SystemProperties;->getInt(Ljava/lang/String;I)I\n'
        )
        files = {
            'smali/t4/g.smali': read % 'v1',
            'smali_classes31/v3/a.smali': read % 'v0',
            'smali/c1/f.smali': wrapper,
        }
        with self.assertRaises(ValueError):
            apply(P.camera_scoped_props, files)
        files['smali_classes31/v3/a.smali'] = read % 'v1'
        out = apply(P.camera_scoped_props, files)
        self.assertIn('"com.oplus.camera.los.LosProps"', out['smali/t4/g.smali'])
        self.assertIn('"com.oplus.camera.los.LosProps"', out['smali_classes31/v3/a.smali'])
        self.assertEqual(out['smali/c1/f.smali'], wrapper)


class ByteSafeIO(unittest.TestCase):
    def test_undecodable_bytes_survive_a_patch(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / 'a.smali'
            raw = b'const-string v0, "com.oplus.burst.capture.single"\n# \xff\xfe\n'
            f.write_bytes(raw)
            P._write(f, P._read(f).replace('.single', ''))
            self.assertEqual(f.read_bytes(), raw.replace(b'.single', b''))


SHIM_TEST_LIST = 'android/os/OplusSystemProperties\nandroid/os/OplusSystemProperties$Holder\ncom/oplus/app/IOplusTaskInfoChangeListener\n'
SP = 'Landroid/os/OplusSystemProperties;'
SHIMMED = 'Lcom/oplus/camera/los/shim/android/os/OplusSystemProperties;'


class ShimRename(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.list = Path(self.td.name) / 'shim_classes.txt'
        self.list.write_text('# test\n' + SHIM_TEST_LIST)
        self.saved, P.SHIM_LIST = P.SHIM_LIST, self.list

    def tearDown(self):
        P.SHIM_LIST = self.saved
        self.td.cleanup()

    def tree(self, files):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for f, text in files.items():
                (root / f).parent.mkdir(parents=True, exist_ok=True)
                (root / f).write_text(text, newline='')
            yield root

    def run_on(self, fn, files):
        for root in self.tree(files):
            fn(root)
            return {p.relative_to(root).as_posix(): p.read_text() for p in sorted(root.rglob('*.smali'))}

    def test_types_are_renamed_strings_are_not(self):
        app = (
            '.class public La/b;\n'
            '.field private static final NAME:Ljava/lang/String; = "' + SP + '"\n'
            '.field private sp:[' + SP + '\n'
            '    const-string v0, "' + SP + '"\n'
            '    invoke-static {v0}, ' + SP + '->get(Ljava/lang/String;)Ljava/lang/String;\n'
            '    check-cast v1, Landroid/os/OplusSystemProperties$Holder;\n'
            '    new-instance v2, Landroid/os/OplusSystemPropertiesX;\n'
            '    new-instance v3, Lx/android/os/OplusSystemProperties;\n'
            '    invoke-virtual {v0, v1}, La/c;->f(IL' + SP[1:] + 'J' + SP + ')V\n'
        )
        out = self.run_on(P.shim_rename, {'smali_classes2/a/b.smali': app})['smali_classes2/a/b.smali']
        self.assertIn('= "' + SP + '"', out)
        self.assertIn('const-string v0, "' + SP + '"', out)
        self.assertIn(':[' + SHIMMED, out)
        self.assertIn(SHIMMED + '->get(', out)
        self.assertIn('Lcom/oplus/camera/los/shim/android/os/OplusSystemProperties$Holder;', out)
        self.assertIn('Landroid/os/OplusSystemPropertiesX;', out)
        self.assertIn('Lx/android/os/OplusSystemProperties;', out)
        self.assertIn('La/c;->f(I' + SHIMMED + 'J' + SHIMMED + ')V', out)

    def test_twice_changes_nothing_more(self):
        app = {'smali/a/b.smali': '.class public La/b;\n    sget-object v0, ' + SP + '->X:I\n'}
        once = self.run_on(P.shim_rename, app)
        self.assertRaises(ValueError, self.run_on, P.shim_rename, once)

    def test_a_class_the_app_defines_moves_with_its_name(self):
        own = '.class public interface abstract Lcom/oplus/app/IOplusTaskInfoChangeListener;\n.super Ljava/lang/Object;\n'
        out = self.run_on(
            P.shim_rename, {'smali_classes3/com/oplus/app/IOplusTaskInfoChangeListener.smali': own}
        )
        self.assertEqual(
            list(out),
            ['smali_classes3/com/oplus/camera/los/shim/com/oplus/app/IOplusTaskInfoChangeListener.smali'],
        )
        self.assertIn(
            '.class public interface abstract Lcom/oplus/camera/los/shim/com/oplus/app/',
            list(out.values())[0],
        )

    def test_no_reference_stops_the_build(self):
        with self.assertRaises(ValueError):
            self.run_on(P.shim_rename, {'smali/a/b.smali': '.class public La/b;\n'})

    def stubs(self):
        return {
            'smali/android/os/OplusSystemProperties.smali': '.class public L' + SP[1:] + '\n'
            '    const-string v0, "' + SP + '"\n'
            '    sget-object v0, Landroid/os/OplusSystemProperties$Holder;->I:' + SP + '\n',
            'smali/android/os/OplusSystemProperties$Holder.smali': '.class Landroid/os/OplusSystemProperties$Holder;\n',
            'smali/com/oplus/app/IOplusTaskInfoChangeListener.smali': '.class public Lcom/oplus/app/IOplusTaskInfoChangeListener;\n',
            'smali/com/oplus/Other.smali': '.class public Lcom/oplus/Other;\n    invoke-static {}, '
            + SP
            + '->x()V\n',
        }

    def test_stubs_keep_originals_and_add_renamed_copies(self):
        out = self.run_on(P.stubs_shim_copies, self.stubs())
        before = self.stubs()
        for f in before:
            if f != 'smali/com/oplus/Other.smali':
                self.assertEqual(out[f], before[f], f)
        copy = out['smali/com/oplus/camera/los/shim/android/os/OplusSystemProperties.smali']
        self.assertTrue(copy.startswith('.class public ' + SHIMMED))
        self.assertIn('const-string v0, "' + SP + '"', copy)
        self.assertIn(
            'Lcom/oplus/camera/los/shim/android/os/OplusSystemProperties$Holder;->I:' + SHIMMED, copy
        )
        self.assertIn(SHIMMED + '->x()V', out['smali/com/oplus/Other.smali'])
        self.assertEqual(len(out), len(before) + 3)

    def test_stubs_without_a_listed_class_stop_the_build(self):
        files = self.stubs()
        del files['smali/com/oplus/app/IOplusTaskInfoChangeListener.smali']
        with self.assertRaises(ValueError):
            self.run_on(P.stubs_shim_copies, files)

    def test_stubs_nest_mate_missing_from_the_list_stops_the_build(self):
        files = self.stubs()
        files['smali/android/os/OplusSystemProperties$1.smali'] = (
            '.class Landroid/os/OplusSystemProperties$1;\n'
        )
        with self.assertRaises(ValueError):
            self.run_on(P.stubs_shim_copies, files)


class ShimList(unittest.TestCase):
    def test_list_matches_the_stubs_jar(self):
        import shim_classes as S

        names = P.shim_classes()
        self.assertEqual(names, sorted(set(names)))
        self.assertGreaterEqual(len(names), 196)
        stubs = S.stubs_classes()
        self.assertFalse([n for n in names if n not in stubs])
        self.assertEqual(S.shadowed(stubs, [set(names)]), names)


if __name__ == '__main__':
    unittest.main()
