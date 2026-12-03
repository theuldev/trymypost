export interface ExtractedJobInfo {
  job_title?: string;
  company_name?: string;
  recruiter_name?: string;
  recruiter_email?: string;
  key_requirements: string[];
  technologies: string[];
  experience_desired: string[];
  location_modality?: string;
  salary_info?: string;
  salary_expectation_required: boolean;
}

export interface EmailGenerationResult {
  recipient_email?: string;
  subject: string;
  body: string;
  extracted_info: ExtractedJobInfo;
  email_id?: string;
  send_status?: 'not_sent' | 'sending' | 'sent' | 'failed' | 'unknown';
  sent_at?: string | null;
  sent_from_email?: string | null;
  gmail_message_id?: string | null;
}

export interface EmailGenerationHistoryItem {
  id: string;
  job_title?: string;
  company_name?: string;
  recipient_email?: string;
  subject: string;
  created_at: string;
  send_status?: 'not_sent' | 'sending' | 'sent' | 'failed' | 'unknown';
  sent_at?: string | null;
  sent_from_email?: string | null;
}

export interface GenerateEmailRequest {
  job_description: string;
}

export interface GenerateEmailResponse {
  task_id: string;
  status: string;
}

export interface EmailGenerationHistoryResponse {
  items: EmailGenerationHistoryItem[];
  total: number;
  page: number;
  page_size: number;
}
