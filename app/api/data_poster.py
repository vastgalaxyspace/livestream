import json
import asyncio
import logging
import os
import copy
import httpx

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

DEFAULT_API_SETTINGS = {
    "endpoint": "https://be.khodalmaa.in/api/v1/project1_data",
    "timeout": 10,
}
CONFIG_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "users.json")

def load_api_settings():
    settings = DEFAULT_API_SETTINGS.copy()
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            config = json.load(f)
        settings.update(config.get("api", {}))
    except (FileNotFoundError, json.JSONDecodeError) as e:
        logger.warning(f"Could not load API config, using defaults: {e}")
    return settings

API_SETTINGS = load_api_settings()

TABLE_SPIKE_ABSOLUTE_JUMP = int(os.getenv("TABLE_SPIKE_ABSOLUTE_JUMP", "10000"))
TABLE_SPIKE_MULTIPLIER = float(os.getenv("TABLE_SPIKE_MULTIPLIER", "2"))
TABLE_MAX_VALUE = int(os.getenv("TABLE_MAX_VALUE", "0"))

try:
    with open("app/config/hardcoded_values.json") as f:
        HARDCODED_NUM1 = json.load(f)
except:
    HARDCODED_NUM1 = {}

# Global variable to store previous call data
_previous_call_data = {}

# Stores the last payload successfully sent for each API request key.
_last_sent_payloads = {}

# Stores the highest OCR value seen for each hardcoded number.
# Example: 128 -> 5205 stays locked until OCR reads a value higher than 5205.
_locked_high_values = {}

# Stores the highest OCR value seen for each table column.
# Example: column 3 -> 5205 stays locked until OCR reads a value higher than 5205.
_locked_table_values = {}

# Suspicious jumps must repeat before they are accepted into the locked value.
_pending_high_jumps = {}
_pending_table_jumps = {}
SPIKE_CONFIRMATION_READS = int(os.getenv("SPIKE_CONFIRMATION_READS", "2"))

def is_over_max_value(current_value):
    return TABLE_MAX_VALUE > 0 and current_value > TABLE_MAX_VALUE

def should_confirm_jump(previous_value, current_value):
    if previous_value is None or current_value <= previous_value:
        return False

    jump = current_value - previous_value
    is_large_jump = jump >= TABLE_SPIKE_ABSOLUTE_JUMP
    is_big_multiplier = previous_value == 0 or current_value >= previous_value * TABLE_SPIKE_MULTIPLIER
    return is_large_jump and is_big_multiplier

def confirm_suspicious_jump(pending_store, key, previous_value, current_value, label):
    fallback_value = previous_value if previous_value is not None else 0

    if is_over_max_value(current_value):
        pending_store.pop(key, None)
        logger.warning(
            f"Ignoring over-limit {label} value for {key}: "
            f"{current_value} -> {fallback_value}"
        )
        return False, fallback_value

    if not should_confirm_jump(previous_value, current_value):
        pending_store.pop(key, None)
        return True, current_value

    pending_value, count = pending_store.get(key, (None, 0))
    if pending_value == current_value:
        count += 1
    else:
        count = 1

    pending_store[key] = (current_value, count)
    if count >= SPIKE_CONFIRMATION_READS:
        pending_store.pop(key, None)
        logger.warning(
            f"Accepted verified {label} jump for {key} after {count} reads: "
            f"{previous_value} -> {current_value}"
        )
        return True, current_value

    logger.warning(
        f"Holding suspicious {label} jump for {key} until verified "
        f"({count}/{SPIKE_CONFIRMATION_READS}): {current_value} -> {fallback_value}"
    )
    return False, fallback_value

def lock_highest_value(key, current_value):
    """
    Keep the highest value for each hardcoded number.
    If OCR reads a lower value later, return the previously locked higher value.
    """
    global _locked_high_values

    previous_value = _locked_high_values.get(key)

    accepted, value = confirm_suspicious_jump(
        _pending_high_jumps,
        key,
        previous_value,
        current_value,
        "entry",
    )
    if not accepted:
        return value

    if previous_value is None or value > previous_value:
        _locked_high_values[key] = value
        return value

    return previous_value

def lock_table_column_value(column, current_value):
    """
    Keep the highest value for each table column.
    If OCR reads a lower value later, return the previously locked higher value.
    If OCR reads a suspiciously large jump, keep the previous value so a bad
    direct entry does not become permanently locked.
    """
    global _locked_table_values

    previous_value = _locked_table_values.get(column)

    accepted, value = confirm_suspicious_jump(
        _pending_table_jumps,
        column,
        previous_value,
        current_value,
        "table",
    )
    if not accepted:
        return value

    if previous_value is None or value > previous_value:
        _locked_table_values[column] = value
        return value

    if value < previous_value:
        logger.info(
            f"Keeping locked table value for column {column}: "
            f"{value} -> {previous_value}"
        )
    return previous_value

def is_suspicious_value(previous_value, current_value):
    if is_over_max_value(current_value):
        return True

    return should_confirm_jump(previous_value, current_value)

def validate_and_replace_zeros(current_data, request_key=None):
    """
    Validates current data and replaces zero values with previous call values.
    If any value in any column is zero, it gets replaced by the previous call value of that column.
    
    Args:
        current_data (dict): Current call data with format {"column": ["key -> value", ...]}
    
    Returns:
        dict: Validated data with zero values replaced by previous values
    """
    global _previous_call_data
    previous_data = _previous_call_data.get(request_key, {})
    validated_data = {}
    
    for column, values in current_data.items():
        validated_values = []
        
        for i, value_str in enumerate(values):
            # Parse the value string (e.g., "126 -> 0")
            if " -> " in value_str:
                key, value = value_str.split(" -> ")
                current_value = int(value)
                
                # If current value is 0 and we have previous data for this column and position
                if current_value == 0 and column in previous_data and i < len(previous_data[column]):
                    # Get the previous value for this position
                    prev_value_str = previous_data[column][i]
                    if " -> " in prev_value_str:
                        _, prev_value = prev_value_str.split(" -> ")
                        # Replace with previous value
                        validated_values.append(f"{key} -> {prev_value}")
                        logger.info(f"🔄 Replaced zero value in column {column}, position {i}: {value_str} -> {key} -> {prev_value}")
                    else:
                        validated_values.append(value_str)
                else:
                    validated_values.append(value_str)
            else:
                validated_values.append(value_str)
        
        validated_data[column] = validated_values
    
    return validated_data

def update_previous_call_data(current_data, request_key=None):
    """
    Updates the previous call data with current data after validation.
    
    Args:
        current_data (dict): Current validated data to store as previous
    """
    global _previous_call_data
    _previous_call_data[request_key] = copy.deepcopy(current_data)
    logger.info("💾 Updated previous call data")

def resolve_request_key(user_info=None, request_key=None):
    """Return the API request key to use, defaulting to 'machine5'."""
    if request_key:
        resolved = request_key
    elif user_info and user_info.get("request_key"):
        resolved = user_info["request_key"]
    else:
        resolved = "machine5"
    logger.info(f"Using request_key: {resolved}")
    return resolved

def mark_payload_sent(request_key, payload):
    _last_sent_payloads[request_key] = copy.deepcopy(payload)

def payload_has_changes(request_key, payload):
    return _last_sent_payloads.get(request_key) != payload

async def post_data(detected, image_path=None, user_info=None, request_key=None):
    # print(f"detect:{detected}")
    if image_path is not None:
        print(f"image_path: {image_path}")
    request_key = resolve_request_key(user_info, request_key)
    output = {}
    for col, keys in HARDCODED_NUM1.items():
        arr = []
        for k in keys:
            ik = int(k)
            try:
                rv = detected[ik]
            except (KeyError, IndexError):
                rv = 0
            rv = lock_highest_value(ik, rv)
            arr.append(f"{ik:03} -> {rv}")
            output[str(col)] = arr
    # Apply validation to replace zero values with previous call values
    validated_output = validate_and_replace_zeros(output, request_key=request_key)
    
    print("request (after validation): \n")
    print(json.dumps(validated_output, indent=2), flush=True)

    if not payload_has_changes(request_key, validated_output):
        logger.info(f"No entry changes for {request_key}; upload skipped")
        update_previous_call_data(validated_output, request_key=request_key)
        return False
    
    # Send validated data to the Khodalmaa API immediately when entries change.
    sent = await send_post(validated_output, request_key=request_key)
    if sent:
        mark_payload_sent(request_key, validated_output)
    # Update previous call data with current validated data
    update_previous_call_data(validated_output, request_key=request_key)
    return sent


async def send_post(data, request_key="machine5"):
    post_start = asyncio.get_running_loop().time()
    try:
        async with httpx.AsyncClient(timeout=API_SETTINGS["timeout"]) as client:
            response = await client.post(
                API_SETTINGS["endpoint"],
                data=json.dumps({request_key: data}),
                headers={"Content-Type": "application/json"}
            )
            print("Status:", response.status_code)
            print("Response:", response.text)
            post_duration = asyncio.get_running_loop().time() - post_start
            logger.info(
                f"Website post duration for {request_key}: "
                f"{post_duration:.2f}s status={response.status_code}"
            )
            if 200 <= response.status_code < 300:
                return True
            logger.warning(f"Upload failed with status {response.status_code}; will retry on next capture")
            return False
    except httpx.RequestError as e:
        post_duration = asyncio.get_running_loop().time() - post_start
        logger.warning(
            f"Website post failed for {request_key} after {post_duration:.2f}s: {e}"
        )
        print(f"Request failed: {e}")
        return False
    except httpx.HTTPStatusError as e:
        post_duration = asyncio.get_running_loop().time() - post_start
        logger.warning(
            f"Website HTTP error for {request_key} after {post_duration:.2f}s: "
            f"{e.response.status_code}"
        )
        print(f"HTTP error: {e.response.status_code} - {e.response.text}")
        return False

async def post_table_data(table_data, image_path=None, user_info=None, request_key=None):
    """
    Post table data extracted from Sub Total row.
    
    Args:
        table_data: Dictionary mapping column numbers (1-10) to their Sub Total values
        image_path: Optional image path for logging
        user_info: Optional user information
        request_key: API request key (kept for caller compatibility)
    """
    if image_path is not None:
        print(f"image_path: {image_path}")
    request_key = resolve_request_key(user_info, request_key)
    
    # Format: List of 10 numbers [value1, value2, ..., value10] for columns 1-10
    # Ensure proper ordering by explicitly iterating columns 1-10 in ascending order
    output = []
    for col_num in sorted(range(1, 11)):  # Columns 1-10 in order (sorted to ensure order)
        value = table_data.get(col_num, 0)
        value = lock_table_column_value(col_num, value)
        output.append(value)
    
    print("request: \n")
    print(json.dumps(output, indent=2), flush=True)

    if not payload_has_changes(request_key, output):
        logger.info(f"No entry changes for {request_key}; upload skipped")
        return False
    
    
    # POST table output to the Khodalmaa API immediately when entries change.
    sent = await send_post(output, request_key=request_key)
    if sent:
        mark_payload_sent(request_key, output)
    return sent

# Test function to demonstrate usage
async def test_khodalmaa_api_post():
    """Test the Khodalmaa API post with sample data"""
    sample_data = {
        128: 42,
        137: 15,
        146: 78,
    }
    
    logger.info("🧪 Testing Khodalmaa API post...")
    await post_data(sample_data)
    logger.info("✅ Test completed!")

if __name__ == "__main__":
    # Run the test
    asyncio.run(test_khodalmaa_api_post())
