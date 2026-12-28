# Build the Karmasheel report

Open the repository root in VS Code. The report lives in
[`docs/Latex/Workforce_Matching_Final_Progress_Report`](../Latex/Workforce_Matching_Final_Progress_Report/).
Keep the capitalization of `Latex`, `Images` and filenames exact for Linux.

## Install once

Install LaTeX Workshop with `code --install-extension James-Yu.latex-workshop`
or search for that ID in Extensions. Choose one setup below.

**macOS** (Intel Ventura supported by BasicTeX 2026)

```sh
brew install --cask basictex
eval "$(/usr/libexec/path_helper)"
sudo tlmgr update --self
sudo tlmgr install latexmk synctex natbib geometry float setspace newtx tex-gyre txfonts fontaxes xstring iftex titlesec ulem chngcntr pdflscape enumitem tocloft fancyhdr ragged2e caption ieeetran xcolor etoolbox xkeyval xpatch carlisle mweights oberdiek
```

Skip BasicTeX if TeX Live is already installed. For a user-owned TeX Live
installation run the package commands without `sudo`.

**Ubuntu or Debian**

```sh
sudo apt update
sudo apt install latexmk texlive-latex-extra texlive-fonts-extra texlive-publishers
```

**Windows** (PowerShell)

```powershell
Invoke-WebRequest https://mirror.ctan.org/systems/texlive/tlnet/install-tl-windows.exe -OutFile "$env:TEMP\install-tl-windows.exe"
& "$env:TEMP\install-tl-windows.exe"
```

Choose the basic scheme in the installer, then open a new PowerShell window and run

```powershell
tlmgr install latexmk synctex natbib geometry float setspace newtx tex-gyre txfonts fontaxes xstring iftex titlesec ulem chngcntr pdflscape enumitem tocloft fancyhdr ragged2e caption ieeetran xcolor etoolbox xkeyval xpatch carlisle mweights oberdiek
```

## Build and navigate

Restart VS Code after installation. Open `main.tex` and save an edit or run
**LaTeX Workshop: Build LaTeX project**. The built-in latexmk recipe runs
pdfLaTeX and BibTeX as needed. From a terminal at the repository root, use

```sh
cd docs/Latex/Workforce_Matching_Final_Progress_Report
latexmk -pdf -synctex=1 -interaction=nonstopmode -file-line-error -outdir=build main.tex
```

Run **LaTeX Workshop: View LaTeX PDF file** to open `build/main.pdf` in a tab.
Use **SyncTeX from cursor** to jump to the PDF. Double-click text in the
preview to jump back to its source.

## Troubleshooting

- If a command is missing, run `latexmk -v` and `pdflatex --version` in the VS Code terminal. Check PATH and fully quit and reopen VS Code.
- For missing packages, check the first error in `build/main.log` and verify the installation commands above. For unresolved citations, check `ref.bib` and `build/main.blg`.
- For stale output or broken navigation, run `latexmk -C -outdir=build main.tex` in the report folder and rebuild. Open the PDF inside `build` and check for `main.synctex.gz` alongside it.
