import type { Schemas } from "./api";

export type Profile = Schemas["ProfileOut"];
export type ProfilesMeta = Schemas["ProfilesMetaOut"];
export type ProfileIn = Schemas["ProfileIn"];

/** A sentence in the channel's voice, built from the choices (no AI: the wizard and the
 * profile page show it as a preview). */
export function sampleSentence(p: Pick<Profile, "address_self" | "address_viewer" | "topic">): string {
  const self = p.address_self.trim() || "mình";
  const viewer = p.address_viewer.trim() || "bạn";
  const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
  const what: Record<string, string> = {
    cooking: "nấu một món thật dễ làm",
    travel: "đi một nơi rất đẹp",
    education: "tìm hiểu một điều thú vị",
    tech: "thử một món đồ công nghệ mới",
    vlog: "kể về một ngày của " + self,
    gaming: "chơi một trò rất vui",
    music: "hát một bài " + self + " rất thích",
  };
  return `Chào ${viewer}, hôm nay ${self} sẽ cùng ${viewer} ${what[p.topic] ?? "làm một điều mới"}. ${cap(viewer)} xem đến cuối nhé!`;
}
