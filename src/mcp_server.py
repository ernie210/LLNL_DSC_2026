import os

import numpy as np
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
try:
    from .skeletonization import skeletonize_mask
except ImportError:
    from skeletonization import skeletonize_mask

from fastmcp import FastMCP

# Initialize the MCP server
mcp = FastMCP("CT Segmentation")

@mcp.tool()
def segment_ct_dataset(
    input_filepath: str,
    output_filepath: str,
    threshold: float,
) -> str:
    """
    Segment a 3D CT dataset using a density threshold.

    Voxels greater than or equal to the threshold become foreground.
    """
    if not os.path.isfile(input_filepath):
        return f"Error: Input file not found: {input_filepath}"

    try:
        ct_data = np.load(input_filepath)

        if ct_data.ndim != 3:
            return (
                "Error: Expected a 3D CT dataset, "
                f"but received an array with shape {ct_data.shape}"
            )

        segmentation_mask = ct_data >= threshold

        output_directory = os.path.dirname(os.path.abspath(output_filepath))
        os.makedirs(output_directory, exist_ok=True)
        np.save(output_filepath, segmentation_mask)

        foreground_voxels = int(np.count_nonzero(segmentation_mask))
        total_voxels = int(segmentation_mask.size)

        return (
            f"Saved segmentation to {output_filepath}. "
            f"Foreground voxels: {foreground_voxels}/{total_voxels}."
        )

    except Exception as error:
        return f"Error while segmenting dataset: {error}"

@mcp.tool()
def visualize_slice(
    input_filepath: str,
    output_filepath: str,
    slice_index: int,
    axis: int = 0,
) -> str:
    """
    Load a 3D NumPy volume and save one 2D slice as an image.

    Args:
        input_filepath: Path to the input 3D .npy file.
        output_filepath: Path for the output image, such as a .png file.
        slice_index: Index of the requested slice.
        axis: Axis along which to slice. Must be 0, 1, or 2.

    Returns:
        A status message describing the saved image or the error.
    """
    if not os.path.isfile(input_filepath):
        return f"Error: Input file not found: {input_filepath}"

    if axis not in (0, 1, 2):
        return f"Error: Axis must be 0, 1, or 2; received {axis}."

    try:
        volume = np.load(input_filepath)

        if volume.ndim != 3:
            return (
                "Error: Expected a 3D dataset, "
                f"but received an array with shape {volume.shape}."
            )

        if not 0 <= slice_index < volume.shape[axis]:
            return (
                f"Error: Slice index {slice_index} is outside the valid "
                f"range 0-{volume.shape[axis] - 1} for axis {axis}."
            )

        slice_2d = np.take(volume, indices=slice_index, axis=axis)

        output_directory = os.path.dirname(os.path.abspath(output_filepath))
        os.makedirs(output_directory, exist_ok=True)

        plt.figure(figsize=(8, 8))
        plt.imshow(slice_2d, cmap="gray")
        plt.title(f"Slice {slice_index} along axis {axis}")
        plt.axis("off")
        plt.tight_layout()
        plt.savefig(output_filepath, dpi=150, bbox_inches="tight")
        plt.close()

        return (
            f"Saved slice {slice_index} from axis {axis} "
            f"to {output_filepath}."
        )

    except Exception as error:
        plt.close("all")
        return f"Error while visualizing slice: {error}"

@mcp.tool()
def skeletonize(input_filepath: str, output_filepath: str) -> str:
    """
    Create a 3D skeleton from an existing segmentation mask.

    This tool wraps the skeletonize_mask function supplied by the
    skeletonization module.

    Args:
        input_filepath: Path to the .npy segmentation mask.
        output_filepath: Path where the resulting .npy skeleton is saved.

    Returns:
        A status message describing the saved skeleton or the error.
    """
    if not os.path.isfile(input_filepath):
        return f"Error: Input file not found: {input_filepath}"

    try:
        mask = np.load(input_filepath)

        if mask.ndim != 3:
            return (
                "Error: Expected a 3D segmentation mask, "
                f"but received an array with shape {mask.shape}."
            )

        output_directory = os.path.dirname(os.path.abspath(output_filepath))
        os.makedirs(output_directory, exist_ok=True)

        skeleton = skeletonize_mask(
            file_path=input_filepath,
            output_path=output_filepath,
        )

        if skeleton is None:
            return "Error: Skeletonization did not produce an output."

        skeleton_voxels = int(np.count_nonzero(skeleton))
        mask_voxels = int(np.count_nonzero(mask))

        return (
            f"Saved skeleton to {output_filepath}. "
            f"Skeleton voxels: {skeleton_voxels}; "
            f"input mask voxels: {mask_voxels}."
        )

    except Exception as error:
        return f"Error while skeletonizing mask: {error}"

if __name__ == "__main__":
    # Run the FastMCP server, exposing the tools over standard I/O (default)
    mcp.run()
