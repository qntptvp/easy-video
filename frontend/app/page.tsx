import ProjectList from "@/components/ProjectList";
import SystemPanel from "@/components/SystemPanel";

export default function Home() {
  return (
    <main className="page home">
      <h1>easy-video</h1>
      <div className="home-grid">
        <ProjectList />
        <SystemPanel />
      </div>
    </main>
  );
}
