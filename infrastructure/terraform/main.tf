# AI Infrastructure Architect Master - Terraform Configuration

terraform {
  required_version = ">= 1.0"
  
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 2.0"
    }
  }
  
  backend "s3" {
    bucket = "infrastructure-architect-tfstate"
    key    = "master/terraform.tfstate"
    region = "us-east-1"
  }
}

provider "aws" {
  region = var.aws_region
}

# VPC for Infrastructure
resource "aws_vpc" "infrastructure" {
  cidr_block           = "10.0.0.0/16"
  enable_dns_hostnames = true
  enable_dns_support   = true
  
  tags = {
    Name        = "infrastructure-architect-vpc"
    ManagedBy   = "AI-Infrastructure-Architect"
    Environment = var.environment
  }
}

# EKS Cluster for Agent Swarms
resource "aws_eks_cluster" "agent_swarms" {
  name     = "infrastructure-architect-cluster"
  role_arn = aws_iam_role.eks_cluster.arn
  version  = "1.28"
  
  vpc_config {
    subnet_ids = aws_subnet.private[*].id
  }
  
  depends_on = [
    aws_iam_role_policy_attachment.eks_cluster_policy
  ]
}

# RDS for Knowledge Base
resource "aws_db_instance" "knowledge_base" {
  identifier           = "infrastructure-kb"
  engine              = "postgres"
  engine_version      = "15.4"
  instance_class      = "db.t3.medium"
  allocated_storage   = 100
  storage_encrypted   = true
  
  db_name  = "infrastructure_kb"
  username = var.db_username
  password = var.db_password
  
  vpc_security_group_ids = [aws_security_group.database.id]
  db_subnet_group_name   = aws_db_subnet_group.database.name
  
  backup_retention_period = 7
  backup_window          = "03:00-04:00"
  maintenance_window     = "mon:04:00-mon:05:00"
  
  tags = {
    Name      = "infrastructure-knowledge-base"
    ManagedBy = "AI-Infrastructure-Architect"
  }
}

# S3 Bucket for Backups
resource "aws_s3_bucket" "backups" {
  bucket = "infrastructure-architect-backups-${var.account_id}"
  
  tags = {
    Name      = "infrastructure-backups"
    ManagedBy = "AI-Infrastructure-Architect"
  }
}

resource "aws_s3_bucket_versioning" "backups" {
  bucket = aws_s3_bucket.backups.id
  
  versioning_configuration {
    status = "Enabled"
  }
}

# CloudWatch Log Group
resource "aws_cloudwatch_log_group" "infrastructure" {
  name              = "/infrastructure-architect/master"
  retention_in_days = 30
  
  tags = {
    Name      = "infrastructure-logs"
    ManagedBy = "AI-Infrastructure-Architect"
  }
}

variables {
  variable "aws_region" {
    description = "AWS region"
    type        = string
    default     = "us-east-1"
  }
  
  variable "environment" {
    description = "Environment name"
    type        = string
    default     = "production"
  }
  
  variable "db_username" {
    description = "Database username"
    type        = string
    sensitive   = true
  }
  
  variable "db_password" {
    description = "Database password"
    type        = string
    sensitive   = true
  }
  
  variable "account_id" {
    description = "AWS Account ID"
    type        = string
  }
}

outputs {
  output "eks_cluster_endpoint" {
    description = "EKS cluster endpoint"
    value       = aws_eks_cluster.agent_swarms.endpoint
  }
  
  output "database_endpoint" {
    description = "Database endpoint"
    value       = aws_db_instance.knowledge_base.endpoint
    sensitive   = true
  }
  
  output "backup_bucket" {
    description = "Backup S3 bucket"
    value       = aws_s3_bucket.backups.id
  }
}