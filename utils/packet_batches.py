def get_batches(
    rendered_packets: list[str], packet_limit: int, character_limit: int
) -> list[list[str]]:
    batches = []
    batch: list[str] = []
    batch_length = 0
    for rendered_packet in rendered_packets:
        if batch and (
            len(batch) == packet_limit
            or batch_length + len(rendered_packet) > character_limit
        ):
            batches.append(batch)
            batch = []
            batch_length = 0
        batch.append(rendered_packet)
        batch_length += len(rendered_packet)
    if batch:
        batches.append(batch)
    return batches
