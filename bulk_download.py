import time
import requests
import sys
import logging
import configparser

API_BASE_URL = "https://api.whatnot.com/api"

def initiate_export_job(headers: dict, operation_type: str) -> str:
    """Starts a new bulk export job on the Whatnot API.

    Args:
        headers: The authentication headers for the API request.
        operation_type: The type of export to perform (e.g.,
            'product_export').

    Returns:
        The unique ID of the created operation.
    """
    graphql_endpoint = "https://api.whatnot.com/graphql"
    mutation = """
        mutation CreateBulkOperation($input: CreateBulkOperationInput!) {
          createBulkOperation(input: $input) {
            operation {
              id
              status
            }
            userErrors {
              field
              message
            }
          }
        }
    """
    variables = {"input": {"operation_type": operation_type}}
    payload = {"query": mutation, "variables": variables}

    logging.info(
        "Requesting bulk export job of type: '%s' via GraphQL...",
        operation_type,
    )

    response = requests.post(graphql_endpoint, headers=headers, json=payload)
    # Raises an HTTPError for bad responses (4xx or 5xx)
    response.raise_for_status()

    response_data = response.json()
    
    has_errors = "errors" in response_data
    user_errors = response_data["data"]["createBulkOperation"]["userErrors"]

    if has_errors or user_errors:
        logging.error("GraphQL error initiating job: %s", response_data)
        raise requests.exceptions.RequestException(
            f"GraphQL error: {response_data}"
        )

    op = response_data["data"]["createBulkOperation"]["operation"]
    operation_id = op["id"]
    logging.info("Successfully initiated job with ID: %s", operation_id)
    return operation_id


def poll_for_completion(
    operation_id: str, headers: dict, poll_interval: int
) -> str | None:
    """Polls the API until the export job is complete or fails.

    Args:
        operation_id: The ID of the job to poll.
        headers: The authentication headers for the API request.
        poll_interval: The number of seconds to wait between checks.

    Returns:
        The result URL if the job is successful, otherwise None.
    """
    logging.info("Polling for job completion...")
    while True:
        url = f"{API_BASE_URL}/bulk_operations/{operation_id}"
        status_response = requests.get(url, headers=headers)
        status_response.raise_for_status()
        
        status_data = status_response.json()
        job_status = status_data['status']
        logging.info("Current job status: %s", job_status)
        
        if job_status == 'COMPLETED':
            logging.info("Export job completed!")
            return status_data.get('result_url')
        elif job_status in ('FAILED', 'CANCELLED'):
            logging.error("Export job failed. Full status: %s", status_data)
            return None
        
        time.sleep(poll_interval)


def download_result_file(result_url: str, output_filename: str):
    """Downloads the result file from a URL and saves it locally."""
    logging.info("Downloading result from: %s", result_url)
    with requests.get(result_url, stream=True) as r:
        r.raise_for_status()
        with open(output_filename, 'wb') as f:
            for chunk in r.iter_content(chunk_size=8192):
                f.write(chunk)
    logging.info("Successfully saved export to '%s'", output_filename)


def main():
    """Runs the bulk export process by calling the Whatnot GraphQL API."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        stream=sys.stdout,
    )
    
    config = configparser.ConfigParser()
    if not config.read('config.ini'):
        logging.error(
            "Error: config.ini not found. Please create it in the same "
            "directory as the executable."
        )
        sys.exit(1)
    
    # Read parameters from config.ini
    operation_type = config.get(
        'whatnot', 'operation_type', fallback='product_export'
    )
    output_filename = config.get(
        'whatnot', 'output_filename', fallback='exported_data.jsonl'
    )
    poll_interval = config.getint(
        'whatnot', 'poll_interval_seconds', fallback=15
    )
    
    logging.info("Configuration loaded:")
    logging.info("  Operation Type: %s", operation_type)
    logging.info("  Output Filename: %s", output_filename)
    logging.info("  Poll Interval: %d seconds", poll_interval)
    
    access_token = config.get('whatnot', 'access_token', fallback=None)

    if not access_token:
        logging.error(
            "Error: access_token not found in config.ini. Please add it "
            "under the [whatnot] section."
        )
        sys.exit(1)
    
    auth_headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    try:
        operation_id = initiate_export_job(auth_headers, operation_type)
        result_url = poll_for_completion(operation_id, auth_headers,
                                         poll_interval)
        if result_url:
            download_result_file(result_url, output_filename)
    except requests.exceptions.RequestException as e:
        logging.error("An API or network error occurred: %s", e)
        sys.exit(1)
        
if __name__ == "__main__":
    main()
