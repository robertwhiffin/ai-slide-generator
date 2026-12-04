import { tipImageUrl } from '@/tips/tips';
import { DidYouKnowModal } from './DidYouKnowModal';
import { useDidYouKnow } from './useDidYouKnow';

export function DidYouKnow() {
  const { tip, close } = useDidYouKnow();
  if (tip === null) return null;
  return <DidYouKnowModal tip={tip} imageUrl={tipImageUrl(tip)} onClose={close} />;
}
