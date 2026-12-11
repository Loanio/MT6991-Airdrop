package main

import (
	"compress/gzip"
	"fmt"
	"io"
	"os"
	"syscall"
)

type bindPair struct {
	source string
	target string
	temp   string
	size   int64
}

func fail(format string, args ...any) {
	fmt.Fprintf(os.Stderr, format+"\n", args...)
	os.Exit(1)
}

func stringTrimSpace(data []byte) string {
	start, end := 0, len(data)
	for start < end && (data[start] == ' ' || data[start] == '\n' || data[start] == '\r' || data[start] == '\t') {
		start++
	}
	for end > start && (data[end-1] == ' ' || data[end-1] == '\n' || data[end-1] == '\r' || data[end-1] == '\t') {
		end--
	}
	return string(data[start:end])
}

func main() {
	ready, err := os.ReadFile("/sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready")
	if err != nil || stringTrimSpace(ready) != "Y" {
		fail("CCCI callback fix is not active")
	}
	if len(os.Args) < 3 || (len(os.Args)-1)%2 != 0 {
		fail("usage: bind-gzip <source.gz> <target.ko> [...]")
	}

	pairs := make([]bindPair, 0, (len(os.Args)-1)/2)
	for i := 1; i < len(os.Args); i += 2 {
		pair := bindPair{
			source: os.Args[i],
			target: os.Args[i+1],
			temp:   fmt.Sprintf("/metadata/airdrop/ksu-wondertap/module-%d.ko", (i-1)/2),
		}
		input, err := os.Open(pair.source)
		if err != nil {
			cleanup(pairs)
			fail("open %s: %v", pair.source, err)
		}
		reader, err := gzip.NewReader(input)
		if err != nil {
			input.Close()
			cleanup(pairs)
			fail("gzip %s: %v", pair.source, err)
		}
		output, err := os.OpenFile(pair.temp, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0600)
		if err != nil {
			reader.Close()
			input.Close()
			cleanup(pairs)
			fail("create %s: %v", pair.temp, err)
		}
		size, copyErr := io.Copy(output, reader)
		syncErr := output.Sync()
		closeOutErr := output.Close()
		closeGzipErr := reader.Close()
		closeInErr := input.Close()
		if copyErr != nil || syncErr != nil || closeOutErr != nil || closeGzipErr != nil || closeInErr != nil || size == 0 {
			cleanup(append(pairs, pair))
			fail("decompress %s failed (bytes=%d): %v %v %v %v %v", pair.source, size, copyErr, syncErr, closeOutErr, closeGzipErr, closeInErr)
		}
		pair.size = size
		pairs = append(pairs, pair)
	}

	mounted := make([]string, 0, len(pairs))
	for _, pair := range pairs {
		info, err := os.Stat(pair.target)
		if err != nil || !info.Mode().IsRegular() {
			rollback(mounted, pairs)
			fail("invalid bind target %s: %v", pair.target, err)
		}
		if err := syscall.Mount(pair.temp, pair.target, "", syscall.MS_BIND, ""); err != nil {
			rollback(mounted, pairs)
			fail("bind %s to %s: %v", pair.temp, pair.target, err)
		}
		mounted = append(mounted, pair.target)
		fmt.Printf("preinit bound %s (%d bytes)\n", pair.target, pair.size)
	}
}

func cleanup(pairs []bindPair) {
	for _, pair := range pairs {
		_ = os.Remove(pair.temp)
	}
}

func rollback(mounted []string, pairs []bindPair) {
	for i := len(mounted) - 1; i >= 0; i-- {
		_ = syscall.Unmount(mounted[i], 0)
	}
	cleanup(pairs)
}
