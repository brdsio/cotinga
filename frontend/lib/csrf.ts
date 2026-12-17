export function csrfToken() {
  const cookie = document.cookie
    .split("; ")
    .find((item) => item.startsWith("cotinga_csrf="))
  return cookie ? decodeURIComponent(cookie.split("=").slice(1).join("=")) : ""
}

export function jsonHeaders() {
  return {
    "Content-Type": "application/json",
    "X-CSRF-Token": csrfToken(),
  }
}
