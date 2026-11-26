import Editor from "@/components/editor/Editor";

export default async function ProjectPage({ params }: PageProps<"/projects/[id]">) {
  const { id } = await params;
  return <Editor projectId={id} />;
}
