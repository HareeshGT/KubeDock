/* Turn raw PTY output into readable plain text. Not a full terminal emulator. */
(function (root) {
  "use strict";
  function terminalText(raw) {
    const text = String(raw)
      // Screen clear: drop everything printed before it.
      .replace(/^[\s\S]*\x1b\[[23]J/, "")
      // OSC (window title etc.), terminated by BEL or ESC \.
      .replace(/\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g, "")
      // CSI (colours, cursor movement, bracketed paste).
      .replace(/\x1b\[[0-?]*[ -\/]*[@-~]/g, "")
      // A sequence cut off at the end of a chunk; it completes with the next one.
      .replace(/\x1b(?:\][^\x07\x1b]*|\[[0-?]*[ -\/]*)?$/, "")
      // Remaining two or three byte escapes.
      .replace(/\x1b[ -\/]*[0-~]/g, "")
      .replace(/\r+\n/g, "\n");
    return text.split("\n").map(line => {
      // A bare carriage return redraws the line (progress bars).
      const parts = line.split("\r").filter(Boolean);
      const out = [];
      for (const ch of parts.length ? parts[parts.length - 1] : "") {
        if (ch === "\b") out.pop();
        else if (ch === "\t" || ch >= " ") out.push(ch);
      }
      return out.join("");
    }).join("\n");
  }
  if (typeof module !== "undefined" && module.exports) module.exports = terminalText;
  else root.terminalText = terminalText;
})(this);
