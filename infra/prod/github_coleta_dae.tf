# Coleta da DAE Jundiai pelo GitHub Actions (01/12/2026). Desde 30/11/2026 o site
# compraeletronica.jundiai.sp.gov.br recusa conexao vinda da AWS (ConnectTimeout no Fargate em
# dias seguidos, com IPs publicos diferentes), mas responde a 24 de 25 pontos de teste no mundo
# e ao runner do GitHub. O workflow .github/workflows/coletar-dae.yml roda o `radar atualizar
# --fontes dae_jundiai` no runner, com esta role: so le a URL do banco no SSM, nada mais.

data "aws_iam_policy_document" "coleta_dae_assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # Agenda (schedule) e disparo manual saem da main: o sub e o da main nos dois casos.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["${var.prefixo_sub_github}:ref:refs/heads/main"]
    }

    # So o workflow da coleta da DAE assume a role (nem o deploy, nem outro da main).
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:job_workflow_ref"
      values   = ["${var.repositorio_github}/.github/workflows/coletar-dae.yml@refs/heads/main"]
    }
  }
}

resource "aws_iam_role" "coleta_dae" {
  name                 = "radar-coleta-dae"
  assume_role_policy   = data.aws_iam_policy_document.coleta_dae_assume.json
  max_session_duration = 3600
}

data "aws_iam_policy_document" "coleta_dae" {
  statement {
    actions   = ["ssm:GetParameter"]
    resources = [aws_ssm_parameter.database_url.arn]
  }

  statement {
    actions   = ["kms:Decrypt"]
    resources = [data.aws_kms_alias.ssm.target_key_arn]

    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.regiao}.amazonaws.com"]
    }
  }
}

resource "aws_iam_role_policy" "coleta_dae" {
  name   = "ler-url-do-banco"
  role   = aws_iam_role.coleta_dae.id
  policy = data.aws_iam_policy_document.coleta_dae.json
}

output "role_coleta_dae_arn" {
  description = "ARN da role da coleta da DAE; vai na variavel de repositorio AWS_ROLE_COLETA_DAE_ARN do GitHub."
  value       = aws_iam_role.coleta_dae.arn
}
