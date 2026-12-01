# O valor real (URL do Neon) e posto a mao, fora do Terraform.
resource "aws_ssm_parameter" "database_url" {
  name = "/radar/prod/database_url"
  type = "SecureString"
  # Write-only: o valor nao vai para o estado. O valor real e posto a mao.
  value_wo         = "preencher"
  value_wo_version = 1
}

# URL do Neon para o papel radar_api (so a API usa). O valor real e posto pelo controlador.
resource "aws_ssm_parameter" "database_url_api" {
  name = "/radar/prod/database_url_api"
  type = "SecureString"
  # Write-only: o valor nao vai para o estado. O valor real e posto pelo controlador.
  value_wo         = "preencher"
  value_wo_version = 1
}

# Chave da API da Anthropic (extração com Claude pela API direta; o Claude 5.x não existe no
# Bedrock deste projeto). Write-only como os outros: o valor real é posto à mão
# (`aws ssm put-parameter --overwrite`), nunca passa pelo estado nem pelo repositório.
resource "aws_ssm_parameter" "anthropic_api_key" {
  name             = "/radar/prod/anthropic_api_key"
  type             = "SecureString"
  value_wo         = "preencher"
  value_wo_version = 1
}
