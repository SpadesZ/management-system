# Password data files added in round 4 (M0 audit round 9): sources, licences, integrity

Every file below is read offline at runtime and pinned by SHA-256 in the code; a missing or altered file refuses
every password ("common_list_unavailable", fail closed). Nothing is downloaded at runtime or at build time.

## confusables_latin.tsv

- Contents: 1,367 characters of other scripts that Unicode lists as confusable with one ASCII letter or digit
  ("<code point hex>\t<ASCII character>").
- SHA-256: `201c1b38db60cd8cacdb95d6aae2ee2193ec7a1a84e9873eac369fef2be5d160` (CONFUSABLES_TABLE_SHA256,
  app/core/password_forms.py).
- Rebuild: `backend/scripts/build_confusables_table.py <wheel>` (reproducible; prints the hash above).
- Source: the PyPI package confusable-homoglyphs 3.3.1,
  `confusable_homoglyphs-3.3.1-py2.py3-none-any.whl`
  (sha256 `84c92cb79dc7f55aa290d0762b2349abd8dee4c16fbe6f99eac978d394e2e6a1`), file
  `confusable_homoglyphs/confusables.json`
  (sha256 `2d8b4774cd9dc6f233a18681bc00423ae270037437f276fc6a8b80630941fe7d`).
- Licences:
  - The package is MIT-licensed (text below; LICENSE in the wheel, sha256
    `35bc04a3af5fb368cd627a83de93d6ad21ba5e51c3555153181458173d9df276`).
  - The data in confusables.json is derived from Unicode Technical Standard #39, confusables.txt,
    Copyright (c) 1991-2024 Unicode, Inc., distributed under the Unicode License v3
    (https://www.unicode.org/license.txt), which permits use, copying and redistribution of the data with this
    copyright and permission notice. Open item: the verbatim Unicode License v3 text could not be fetched in the
    build environment (unicode.org was not reachable); it must be added to this file before a release that ships
    the table (docs/Known_Defects.md MS-D105).

```
The MIT License (MIT)

Copyright (c) 2016-2018 Victor Felder, 2024 Elena Grandi

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## password_lexicon.txt.gz

- Contents: 71,213 words, most frequent first: every run of 3 to 24 letters (accents removed, lowercase) that at
  least two entries of common_passwords.txt.gz contain. The rank of a word is its line number.
- SHA-256: `a1ef4064d00a8e548fc3a12f313442906338e37f977c18850f44c52645e2ad66` (LEXICON_FILE_SHA256,
  app/core/password_composition.py).
- Rebuild: `backend/scripts/build_password_lexicon.py` (reproducible from the pinned common_passwords.txt.gz; two
  runs gave the same hash).
- Licence: derived from common_passwords.txt.gz, whose source and MIT licence are in COMMON_PASSWORDS_LICENSE.txt.

## Syllables, Zhuyin keyboard, Chinese words, Taiwan surnames (app/core/password_multilingual.py)

- Written for this project from public standards and common knowledge: the Hanyu Pinyin syllable inventory, the
  Zhuyin (Bopomofo) symbols and the standard (Dai-Chien) Zhuyin keyboard layout, Wade-Giles, Tongyong and Taiwan
  passport romanisation, the Russian ЙЦУКЕН and Korean 2-set layouts, BGN/PCGN-style Russian and modern Greek
  romanisation, and the most common Taiwan surnames. No third-party list or code is copied; the project's own
  licence applies.
