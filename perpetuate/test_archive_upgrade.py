from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class ArchiveUpgradeTests(TransactionTestCase):
    def test_populated_archive_upgrade_preserves_real_vote_rows(self):
        old_target = [('perpetuate', '0003_attribute_lore_to_author')]
        new_target = [('perpetuate', '0006_reconcile_archive_votes')]
        executor = MigrationExecutor(connection)
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(new_target))
        executor.migrate(old_target)
        old = executor.loader.project_state(old_target).apps
        subject = old.get_model('perpetuate', 'Subject').objects.create(
            code='FIX101', title='Migration fixture', title_normalized='migration fixture',
            slug='archive-upgrade-fixture',
        )
        resources = old.get_model('perpetuate', 'ResourceContribution').objects
        popular = resources.create(title='Synthetic and genuine', subject=subject, likes_count=72)
        inflated = resources.create(title='Synthetic only', subject=subject, likes_count=48)
        voter = old.get_model('accounts', 'User').objects.create(
            username='migration-voter', enrollment_number='2024BCSE199',
            email='migration-voter@example.test', phone_number='9999990199',
        )
        votes = old.get_model('perpetuate', 'ResourceLike').objects
        vote = votes.create(resource=popular, user=voter)

        executor = MigrationExecutor(connection)
        executor.migrate(new_target)
        new = executor.loader.project_state(new_target).apps
        resources = new.get_model('perpetuate', 'ResourceContribution').objects
        actual = new.get_model('perpetuate', 'ResourceLike').objects.get()
        self.assertEqual((actual.pk, actual.resource_id, actual.user_id), (vote.pk, popular.pk, voter.pk))
        self.assertEqual(resources.get(pk=popular.pk).likes_count, 1)
        self.assertEqual(resources.get(pk=inflated.pk).likes_count, 0)
        self.assertTrue(resources.get(pk=popular.pk).is_public_sample)
