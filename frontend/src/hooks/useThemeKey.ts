import { useEffect, useState } from "react";

/** Changes whenever the `dark` class on <html> toggles, so charts can re-read CSS vars. */
export function useThemeKey(): string {
  const read = () => (document.documentElement.classList.contains("dark") ? "dark" : "light");
  const [key, setKey] = useState(read);
  useEffect(() => {
    const obs = new MutationObserver(() => setKey(read()));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => obs.disconnect();
  }, []);
  return key;
}
