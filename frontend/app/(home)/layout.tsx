import HomeTabs from "@/components/HomeTabs";
import ThemePicker from "@/components/ThemePicker";

/** The app's outer pages (projects, system, agent) share a title and a tab bar. */
export default function HomeLayout({ children }: LayoutProps<"/">) {
  return (
    <main className="page home">
      <header className="home-head">
        <h1>easy-video</h1>
        <HomeTabs />
        <ThemePicker />
      </header>
      {children}
    </main>
  );
}
