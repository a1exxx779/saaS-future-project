import PagePanel from './PagePanel';

/** Instead of a page of settings somebody may not see: what it is for, and who may. The server refuses them too. */
export default function NotForYou({ title, what, server = false }: { title: string; what: string; server?: boolean }) {
  return <PagePanel title={title} note={`${what} Only ${server ? 'the people who run this server' : 'an admin of your organization'} can see and change this.`} />;
}
