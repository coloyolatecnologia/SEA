from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("assessments", "0018_exam_fixed_max_score_thresholds"),
    ]

    operations = [
        migrations.AddField(
            model_name="exam",
            name="draft_token",
            field=models.CharField(
                blank=True, db_index=True, default="", max_length=64
            ),
        ),
        migrations.AddConstraint(
            model_name="exam",
            constraint=models.UniqueConstraint(
                condition=models.Q(("draft_token", ""), _negated=True),
                fields=("creator", "draft_token"),
                name="unique_creator_draft_token",
            ),
        ),
    ]
