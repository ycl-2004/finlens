import { useEffect } from "react";
import { useLocation } from "react-router";

/** The search and filters each list was last left with, for the links that lead back to it. */
const lastSearch = new Map<string, string>();

/** For a list page: remembers the choices in its address. */
export function useListAddress() {
  const { pathname, search } = useLocation();
  useEffect(() => {
    lastSearch.set(pathname, search);
  }, [pathname, search]);
}

/** The address of the list at `path`, as the reader left it. */
export const listAddress = (path: "/" | "/reports") => `${path}${lastSearch.get(path) ?? ""}`;
