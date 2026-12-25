# 25.12.26

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("searchapp", "0012_arrmediarequest_last_error"),
    ]

    operations = [
        migrations.AddField(
            model_name="arrlanguagecheck",
            name="upcoming",
            field=models.BooleanField(default=False),
        ),
    ]
