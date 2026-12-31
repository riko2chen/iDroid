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
	settingsHighFrameKey = "CADisableMinimumFrameDurationOnPhone"
	maxSettingsInfoSize  = 1 << 20
)

func duoSettingsCmd(args []string) error {
	flags := flag.NewFlagSet("duo-settings", flag.ExitOnError)
	root := flags.String("root", "", "the installed iPhone Duo root")
	flags.Parse(args)
	if *root == "" || flags.NArg() != 0 {
		usage()
	}
	return prepareDuoSettingsInfo(*root)
}

// Prepare the preferences bundle metadata that allows a Settings display link
// to request ProMotion rates. ikernel serves it to that app on eligible boots.
func prepareDuoSettingsInfo(root string) error {
	guest, err := os.OpenRoot(root)
	if err != nil {
		return err
	}
	defer guest.Close()
	source, err := guest.OpenFile(settingsInfoPlist, os.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0)
	if err != nil {
		return err
	}
	defer source.Close()
	info, err := source.Stat()
	if err != nil {
		return err
	}
	if !info.Mode().IsRegular() || info.Size() > maxSettingsInfoSize {
		return fmt.Errorf("unexpected Settings Info.plist type or size")
	}
	raw, err := io.ReadAll(io.LimitReader(source, maxSettingsInfoSize+1))
	if err != nil {
		return err
	}
	if len(raw) > maxSettingsInfoSize {
		return fmt.Errorf("Settings Info.plist exceeds %d bytes", maxSettingsInfoSize)
	}
	var doc map[string]any
	if _, err := plist.Unmarshal(raw, &doc); err != nil {
		return fmt.Errorf("decode Settings Info.plist: %w", err)
	}
	if doc["CFBundleIdentifier"] != "com.apple.Preferences" || doc["CFBundleExecutable"] != "Preferences" {
		return fmt.Errorf("unexpected identity in Settings Info.plist")
	}
	if doc[settingsHighFrameKey] != true {
		doc[settingsHighFrameKey] = true
		raw, err = plist.Marshal(doc, plist.BinaryFormat)
		if err != nil {
			return fmt.Errorf("encode Settings Info.plist: %w", err)
		}
	}
	if err := guest.MkdirAll(filepath.Dir(duoSettingsInfoPlist), 0755); err != nil {
		return err
	}
	id, err := randomUUID()
	if err != nil {
		return err
	}
	tmp := duoSettingsInfoPlist + "." + id
	out, err := guest.OpenFile(tmp, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0644)
	if err != nil {
		return err
	}
	defer guest.Remove(tmp)
	_, writeErr := out.Write(raw)
	if err := errors.Join(writeErr, out.Close()); err != nil {
		return err
	}
	return guest.Rename(tmp, duoSettingsInfoPlist)
}
