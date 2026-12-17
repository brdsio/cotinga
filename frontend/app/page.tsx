import { redirect } from "next/navigation"

// The home is the first item of the menu, with or without operations: before
// the first one, the investments list is where it gets registered.
export default function Home() {
  redirect("/investments")
}
