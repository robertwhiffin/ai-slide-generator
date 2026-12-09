import { tipImageUrl } from '@/tips/tips';
import { DidYouKnowModal } from './DidYouKnowModal';
import { useDidYouKnow } from './useDidYouKnow';

export function DidYouKnow() {
  const { tip, position, count, close, next, previous } = useDidYouKnow();
  if (tip === null) return null;
  return (
    <DidYouKnowModal
      tip={tip}
      imageUrl={tipImageUrl(tip)}
      position={position}
      count={count}
      onPrevious={previous}
      onNext={next}
      onClose={close}
    />
  );
}
