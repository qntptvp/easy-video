import SideNav from "@/components/SideNav";

/** The app's outer pages share a navigation column on the left (docs/outer-pages-ui-proposal.md). */
export default function HomeLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="shell">
      <SideNav />
      <main className="shell-main home">{children}</main>
    </div>
  );
}
