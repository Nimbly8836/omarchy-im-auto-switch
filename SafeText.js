.pragma library

// Neutralizes markup and control characters before passing dynamic values to
// shared components (such as tooltips) whose internal Text format is not
// directly controllable by the plugin.
function sanitizeText(value, maxLen) {
  var limit = (typeof maxLen === "number" && maxLen > 0) ? Math.floor(maxLen) : 80
  var text = String(value === undefined || value === null ? "" : value)
  // Strip ASCII control characters and zero-width formatting characters.
  text = text.replace(/[\u0000-\u001F\u007F\u200B-\u200F\u202A-\u202E]/g, " ")
  // Neutralize HTML/Qt rich-text delimiters so AutoText sinks cannot parse tags.
  text = text.replace(/&/g, "&amp;").replace(/</g, "\u2039").replace(/>/g, "\u203A")
  text = text.replace(/\s+/g, " ").trim()
  if (text.length > limit) {
    text = text.slice(0, Math.max(1, limit - 1)).trim() + "\u2026"
  }
  return text
}

// Plain-text cleaner for QML Text.PlainText bindings: removes control chars and
// bounds length without HTML-escaping ampersands.
function cleanPlainText(value, maxLen) {
  var limit = (typeof maxLen === "number" && maxLen > 0) ? Math.floor(maxLen) : 80
  var text = String(value === undefined || value === null ? "" : value)
  text = text.replace(/[\u0000-\u001F\u007F]/g, " ").replace(/\s+/g, " ").trim()
  if (text.length > limit) {
    text = text.slice(0, Math.max(1, limit - 1)).trim() + "\u2026"
  }
  return text
}

function isDirectEnglishIm(imName) {
  var name = String(imName || "").trim().toLowerCase()
  if (!name) return true
  return name.indexOf("keyboard-") === 0
}

function containsCaseInsensitive(list, value) {
  if (!Array.isArray(list)) return false
  var target = String(value || "").trim().toLowerCase()
  if (!target) return false
  for (var i = 0; i < list.length; i++) {
    if (String(list[i] || "").trim().toLowerCase() === target) return true
  }
  return false
}
