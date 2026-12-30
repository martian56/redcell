import { toast } from '@/components/ui/toast';

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    toast('Could not copy to clipboard', 'error');
    return false;
  }
}
