import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import Workspace from "../../team";

export default async function IncidentPage({
  params,
}: {
  params: Promise<{ number: string }>;
}) {
  if (!(await cookies()).has("access_token")) redirect("/login?expired=1");
  const { number } = await params;
  if (!/^[1-9]\d{5}$/.test(number)) notFound();
  return <Workspace incidentNumber={Number(number)} />;
}
