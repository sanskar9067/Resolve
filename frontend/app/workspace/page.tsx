import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import Team from "./team";

export default async function Workspace() {
  const session = await cookies();
  if (!session.has("access_token")) redirect("/login?expired=1");
  return <Team />;
}
