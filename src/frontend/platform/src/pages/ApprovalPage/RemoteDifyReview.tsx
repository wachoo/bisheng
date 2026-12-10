import { useTranslation } from 'react-i18next';
import type { ApprovalInstanceDetail } from '@/controllers/API/approval';

interface RemoteDifyReviewProps {
  review?: ApprovalInstanceDetail['remote_dify_review'];
}

export function RemoteDifyReview({ review }: RemoteDifyReviewProps) {
  const { t } = useTranslation();
  if (!review) return null;

  return (
    <section className="my-3 space-y-2 text-body-sm">
      <h3 className="font-medium">{t('remoteDify.reviewTitle')}</h3>
      <dl className="grid gap-2">
        <div>
          <dt className="text-text-3">{t('remoteDify.submittedUrl')}</dt>
          <dd className="break-all">{review.submitted_url}</dd>
        </div>
        {review.previous_url && (
          <div>
            <dt className="text-text-3">{t('remoteDify.previousUrl')}</dt>
            <dd className="break-all">{review.previous_url}</dd>
          </div>
        )}
      </dl>
    </section>
  );
}
