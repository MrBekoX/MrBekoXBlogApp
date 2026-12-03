import { fetchTags } from '@/lib/server-api';
import { IdeInspectorClient } from './ide-inspector-client';

export async function IdeSidebarRight() {
  const tags = await fetchTags();
  return <IdeInspectorClient tags={tags || []} />;
}
