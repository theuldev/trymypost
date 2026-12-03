export function applyTheme(root: HTMLElement, dark: boolean): void {
  root.classList.toggle("dark", dark);
  root.style.colorScheme = dark ? "dark" : "light";
}
