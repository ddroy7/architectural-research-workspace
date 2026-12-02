// Copies PDF.js character maps and standard fonts into public/ so PDFs render fully offline.
import { cpSync, mkdirSync } from "node:fs";
mkdirSync("public/pdfjs", { recursive: true });
for (const d of ["cmaps", "standard_fonts"]) cpSync(`node_modules/pdfjs-dist/${d}`, `public/pdfjs/${d}`, { recursive: true });
