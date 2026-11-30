import { createFileRoute } from "@tanstack/react-router";
import { ProfilePage } from "../../features/career/ProfilePage";

export const Route = createFileRoute("/_app/career_/$slug")({
  component: Profile,
});

function Profile() {
  const { slug } = Route.useParams();
  return <ProfilePage slug={slug} />;
}
