export function publicationWarning(state) {
  const active = ['queued', 'running'].includes(state.job?.status)
    && ['publish', 'rollback'].includes(state.job?.action);
  if (active) return '';
  if (state.online.status === 'managed_pending_connection') return 'La publication doit être activée par votre agence.';
  if (state.online.status === 'recovery_required' && !state.online.verified)
    return 'Publication suspendue. Restaurez une version depuis l’historique.';
  if (['failed', 'interrupted'].includes(state.last_publication_job?.status))
    return 'La dernière publication a échoué. La publication précédente est conservée.';
  return '';
}
