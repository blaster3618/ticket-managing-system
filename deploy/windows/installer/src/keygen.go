// portal-keygen creates the two recovery files for a new, access-restricted install.
package main

import (
	"errors"
	"fmt"
	"os"

	"filippo.io/age"
)

func create(path string, value string) error {
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	_, err = f.WriteString(value + "\n")
	if err == nil {
		err = f.Sync()
	}
	if err = errors.Join(err, f.Close()); err != nil {
		os.Remove(path)
	}
	return err
}

func generate(private, public string) error {
	for _, path := range []string{private, public} {
		if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
			return errors.New("unavailable output")
		}
	}
	id, err := age.GenerateX25519Identity()
	if err != nil {
		return err
	}
	if err = create(private, id.String()); err != nil {
		return err
	}
	if err = create(public, id.Recipient().String()); err != nil {
		os.Remove(private)
	}
	return err
}

func main() {
	if len(os.Args) != 3 || generate(os.Args[1], os.Args[2]) != nil {
		fmt.Fprintln(os.Stderr, "Could not create both new backup files. Check the protected folder and existing files.")
		os.Exit(1)
	}
}
