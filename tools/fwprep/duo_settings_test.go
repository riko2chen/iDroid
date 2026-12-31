// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"bytes"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/blacktop/go-plist"
)

func TestPrepareDuoSettingsInfo(t *testing.T) {
	for _, format := range []struct {
		name  string
		value int
	}{{"binary", plist.BinaryFormat}, {"xml", plist.XMLFormat}} {
		t.Run(format.name, func(t *testing.T) {
			root := t.TempDir()
			original := filepath.Join(root, settingsInfoPlist)
			expected := map[string]any{
				"CFBundleIdentifier": "com.apple.Preferences",
				"CFBundleExecutable": "Preferences",
				"example":            map[string]any{"nested": []any{"Unicode 字", []byte{1, 2, 3}, true}},
			}
			writeSettingsInfoFixture(t, original, expected, format.value)
			before, err := os.ReadFile(original)
			if err != nil {
				t.Fatal(err)
			}
			if err := duoSettingsCmd([]string{"-root", root}); err != nil {
				t.Fatal(err)
			}
			after, err := os.ReadFile(original)
			if err != nil || !bytes.Equal(before, after) {
				t.Fatalf("original changed: %v", err)
			}
			generated := filepath.Join(root, duoSettingsInfoPlist)
			contents, err := os.ReadFile(generated)
			if err != nil {
				t.Fatal(err)
			}
			var got map[string]any
			if _, err := plist.Unmarshal(contents, &got); err != nil {
				t.Fatal(err)
			}
			expected[settingsHighFrameKey] = true
			if !reflect.DeepEqual(got, expected) {
				t.Fatalf("unexpected Settings fields: %#v", got)
			}
			if err := prepareDuoRefreshInfo(root, duoSettingsBundle); err != nil {
				t.Fatal(err)
			}
			if err := os.Remove(original); err != nil {
				t.Fatal(err)
			}
			if err := prepareDuoRefreshInfo(root, duoSettingsBundle); err == nil {
				t.Fatal("a previous copy must not enable the current boot without the original")
			}
		})
	}
}

func TestPrepareDuoSettingsInfoBlocksRootEscapes(t *testing.T) {
	root, outside := t.TempDir(), t.TempDir()
	original := filepath.Join(root, settingsInfoPlist)
	if err := os.MkdirAll(filepath.Dir(original), 0755); err != nil {
		t.Fatal(err)
	}
	outsideSource := filepath.Join(outside, "Info.plist")
	doc := map[string]any{
		"CFBundleIdentifier": "com.apple.Preferences",
		"CFBundleExecutable": "Preferences",
	}
	writeSettingsInfoFixture(t, outsideSource, doc, plist.BinaryFormat)
	if err := os.Symlink(outsideSource, original); err != nil {
		t.Fatal(err)
	}
	if err := prepareDuoRefreshInfo(root, duoSettingsBundle); err == nil {
		t.Fatal("accepted an original symlink")
	}
	if err := os.Remove(original); err != nil {
		t.Fatal(err)
	}
	writeSettingsInfoFixture(t, original, doc, plist.BinaryFormat)
	dir := filepath.Dir(filepath.Join(root, duoSettingsInfoPlist))
	if err := os.MkdirAll(filepath.Dir(dir), 0755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(outside, dir); err != nil {
		t.Fatal(err)
	}
	if err := prepareDuoRefreshInfo(root, duoSettingsBundle); err == nil {
		t.Fatal("accepted an output directory outside the guest")
	}
	entries, err := os.ReadDir(outside)
	if err != nil || len(entries) != 1 {
		t.Fatalf("wrote to outside directory: %v, %v", entries, err)
	}
}

func TestPrepareDuoSettingsInfoRejectsOtherBundle(t *testing.T) {
	root := t.TempDir()
	writeSettingsInfoFixture(t, filepath.Join(root, settingsInfoPlist), map[string]any{
		"CFBundleIdentifier": "com.example.OtherApp",
		"CFBundleExecutable": "Preferences",
	}, plist.BinaryFormat)
	if err := prepareDuoRefreshInfo(root, duoSettingsBundle); err == nil {
		t.Fatal("accepted a plist for another bundle")
	}
}

func TestPrepareDuoHomeInfo(t *testing.T) {
	root := t.TempDir()
	original := filepath.Join(root, springBoardInfoPlist)
	want := map[string]any{
		"CFBundleIdentifier":  "com.apple.springboard",
		"CFBundleExecutable":  "SpringBoard",
		"CFBundleDisplayName": "Example Home",
		settingsHighFrameKey:  false,
	}
	writeSettingsInfoFixture(t, original, want, plist.BinaryFormat)
	before, err := os.ReadFile(original)
	if err != nil {
		t.Fatal(err)
	}
	if err := duoSettingsCmd([]string{"-root", root, "-home"}); err != nil {
		t.Fatal(err)
	}
	if after, err := os.ReadFile(original); err != nil || !bytes.Equal(before, after) {
		t.Fatalf("original SpringBoard plist changed: %v", err)
	}
	if _, err := os.Stat(filepath.Join(root, duoSettingsInfoPlist)); !os.IsNotExist(err) {
		t.Fatalf("-home made a Settings copy: %v", err)
	}
	copyContents, err := os.ReadFile(filepath.Join(root, duoHomeInfoPlist))
	if err != nil {
		t.Fatal(err)
	}
	var got map[string]any
	if _, err := plist.Unmarshal(copyContents, &got); err != nil {
		t.Fatal(err)
	}
	want[settingsHighFrameKey] = true
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("unexpected SpringBoard fields: %#v", got)
	}
}

func writeSettingsInfoFixture(t *testing.T, path string, doc map[string]any, format int) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
		t.Fatal(err)
	}
	b, err := plist.Marshal(doc, format)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, b, 0644); err != nil {
		t.Fatal(err)
	}
}
