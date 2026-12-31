// SPDX-License-Identifier: GPL-3.0-or-later

package main

import (
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"

	"github.com/blacktop/go-plist"
	"golang.org/x/sys/unix"
)

const (
	settingsInfoPlist    = "Applications/Preferences.app/Info.plist"
	duoSettingsInfoPlist = "System/Library/Caches/idroid/Preferences-HighRefresh.plist"
	springBoardInfoPlist = "System/Library/CoreServices/SpringBoard.app/Info.plist"
	duoHomeInfoPlist     = "System/Library/Caches/idroid/SpringBoard-HighRefresh.plist"
	settingsHighFrameKey = "CADisableMinimumFrameDurationOnPhone"
	maxRefreshInfoSize   = 1 << 20
)

type duoRefreshBundle struct {
	info, cache, identifier, executable string
}

var duoSettingsBundle = duoRefreshBundle{
	info: settingsInfoPlist, cache: duoSettingsInfoPlist,
	identifier: "com.apple.Preferences", executable: "Preferences",
}

var duoHomeBundle = duoRefreshBundle{
	info: springBoardInfoPlist, cache: duoHomeInfoPlist,
	identifier: "com.apple.springboard", executable: "SpringBoard",
}

func duoSettingsCmd(args []string) error {
	flags := flag.NewFlagSet("duo-settings", flag.ExitOnError)
	root := flags.String("root", "", "the installed iPhone Duo root")
	home := flags.Bool("home", false, "prepare SpringBoard's metadata instead of Settings'")
	flags.Parse(args)
	if *root == "" || flags.NArg() != 0 {
		usage()
	}
	if *home {
		return prepareDuoRefreshInfo(*root, duoHomeBundle)
	}
	return prepareDuoRefreshInfo(*root, duoSettingsBundle)
}

// Prepare the metadata that allows an app's display link to request ProMotion
// rates. ikernel serves the copy to that bundle on eligible boots.
func prepareDuoRefreshInfo(root string, bundle duoRefreshBundle) error {
	guest, err := os.OpenRoot(root)
	if err != nil {
		return err
	}
	defer guest.Close()
	source, err := guest.OpenFile(bundle.info, os.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0)
	if err != nil {
		return err
	}
	defer source.Close()
	info, err := source.Stat()
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() || info.Size() > maxRefreshInfoSize {
		return fmt.Errorf("unexpected file type or size: %s", bundle.info)
	}
	raw, err := io.ReadAll(io.LimitReader(source, maxRefreshInfoSize+1))
	if err != nil {
		return err
	}
	if len(raw) > maxRefreshInfoSize {
		return fmt.Errorf("%s exceeds %d bytes", bundle.info, maxRefreshInfoSize)
	}
	var doc map[string]any
	if _, err := plist.Unmarshal(raw, &doc); err != nil {
		return fmt.Errorf("decode %s: %w", bundle.info, err)
	}
	if doc["CFBundleIdentifier"] != bundle.identifier || doc["CFBundleExecutable"] != bundle.executable {
		return fmt.Errorf("unexpected bundle identity in %s", bundle.info)
	}
	if doc[settingsHighFrameKey] != true {
		doc[settingsHighFrameKey] = true
		raw, err = plist.Marshal(doc, plist.BinaryFormat)
		if err != nil {
			return fmt.Errorf("encode %s: %w", bundle.info, err)
		}
	}
	if err := guest.MkdirAll(filepath.Dir(bundle.cache), 0755); err != nil {
		return err
	}
	id, err := randomUUID()
	if err != nil {
		return err
	}
	tmp := bundle.cache + "." + id
	out, err := guest.OpenFile(tmp, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0644)
	if err != nil {
		return err
	}
	defer guest.Remove(tmp)
	_, writeErr := out.Write(raw)
	if err := errors.Join(writeErr, out.Close()); err != nil {
		return err
	}
	return guest.Rename(tmp, bundle.cache)
}
