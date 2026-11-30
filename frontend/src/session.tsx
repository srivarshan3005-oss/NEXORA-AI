import { createContext, useContext } from "react";
export type Me = { id: number; username: string; role: string };
export const MeCtx = createContext<{ me: Me; logout: () => Promise<void>; theme: string; setTheme: (t: string) => void }>({ me: { id: 0, username: "", role: "user" }, logout: async () => {}, theme: "system", setTheme: () => {} });
export const useMe = () => useContext(MeCtx);
export const navigate = (page: string) => { window.location.hash = "#/" + page; };
