import { useEffect, useState } from "react";

const PHONE_QUERY = "(max-width: 639px)";

function readPhone(): boolean {
  return typeof window !== "undefined" && window.matchMedia(PHONE_QUERY).matches;
}

/** True below Tailwind `sm` (640 px). Desktop layout stays unchanged. */
export function useIsPhone(): boolean {
  const [phone, setPhone] = useState(readPhone);

  useEffect(() => {
    const media = window.matchMedia(PHONE_QUERY);
    const sync = () => setPhone(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);

  return phone;
}
