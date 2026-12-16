"""Shared building blocks for the document steganography prototypes.

    envelope   versioned payload envelope (magic, version, length, CRC32)
    lsbbytes   spatial LSB codec for lossless 8-bit images
    jpegdct    DCT-coefficient codec for baseline JPEG (keeps JPEG as JPEG)

Imported as a package so the pieces can share code without the
file-path/alias loading the per-format prototypes need.
"""
